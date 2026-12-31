"""OS process inspection, spawn/reap, graceful stop, and bind-race diagnostics mixin."""

from __future__ import annotations

import math
import stat
import sys
from typing import TYPE_CHECKING, Any

from ._facade import _facade

if TYPE_CHECKING:
    from ..process_spec import ProcessSpec as ManagedProcess
    from ..service_diagnostics import ServiceProbe
    from .models import _GracefulStopIdentity


class ProcessControlMixin:
    """Process spawning, signaling, readiness waiting, graceful stop, and rollback."""

    @staticmethod
    def _pid_exists(pid: int, *, platform_name: str | None = None) -> bool:
        sm = _facade()
        platform_name = platform_name or sm.os.name
        if platform_name == "nt":
            try:
                result = sm.subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-Command",
                        (
                            f"if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) "
                            "{ exit 0 } else { exit 1 }"
                        ),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=5,
                    shell=False,
                )
            except (OSError, sm.subprocess.SubprocessError):
                return True
            return result.returncode == 0
        try:
            sm.os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            status = sm.subprocess.run(
                ["ps", "-p", str(pid), "-o", "stat="],
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
                shell=False,
            )
            if status.returncode == 0 and status.stdout.strip().startswith("Z"):
                return False
        except (OSError, sm.subprocess.SubprocessError):
            pass
        return True

    @staticmethod
    def _command_line(pid: int, *, platform_name: str | None = None) -> str:
        sm = _facade()
        platform_name = platform_name or sm.os.name
        command = (
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                (
                    f"$process = Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'; "
                    f"if ($null -ne $process) {{ $process.CommandLine }}"
                ),
            ]
            if platform_name == "nt"
            else ["ps", "-p", str(pid), "-o", "command="]
        )
        try:
            result = sm.subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
                shell=False,
            )
            return result.stdout.strip() if result.returncode == 0 else ""
        except (OSError, sm.subprocess.SubprocessError):
            return ""

    def _terminate_pid(
        self,
        pid: int,
        *,
        force: bool,
        platform_name: str | None = None,
    ) -> None:
        sm = _facade()
        platform_name = platform_name or sm.os.name
        if platform_name != "nt":
            try:
                sm.os.killpg(pid, sm.signal.SIGKILL if force else sm.signal.SIGTERM)
            except ProcessLookupError:
                return
            return
        command = ["taskkill.exe", "/PID", str(pid), "/T"]
        if force:
            command.append("/F")
        try:
            result = sm.subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
            )
        except (OSError, sm.subprocess.SubprocessError) as exc:
            raise sm.ServiceManagerError("无法停止 Windows 服务进程树") from exc
        if force and result.returncode != 0 and self._pid_exists(pid):
            raise sm.ServiceManagerError("无法停止 Windows 服务进程树")

    def _owned_state(self, process: ManagedProcess) -> dict[str, Any] | None:
        sm = _facade()
        state = self._read_state(process)
        if state is None:
            return None
        pid = state["pid"]
        if not self._pid_exists(pid):
            self._state_path(process.role).unlink(missing_ok=True)
            return None
        command_line = self._command_line(pid)
        if not command_line or any(part not in command_line for part in process.signature):
            raise sm.ServiceManagerError(f"{process.role} PID 已被其他进程占用，拒绝操作")
        return state

    @staticmethod
    def _terminate_failed_spawn(child: Any, *, platform_name: str | None = None) -> None:
        """Terminate and reap the exact just-created child after state write failure."""
        sm = _facade()
        platform_name = platform_name or sm.os.name
        try:
            if platform_name == "nt":
                child.terminate()
            else:
                sm.os.killpg(child.pid, sm.signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass
        try:
            child.wait(timeout=2)
            return
        except sm.subprocess.TimeoutExpired:
            pass
        except (OSError, sm.subprocess.SubprocessError):
            sm.log.warning("research_service_failed_spawn_wait_failed")
        try:
            if platform_name == "nt":
                child.kill()
            else:
                sm.os.killpg(child.pid, sm.signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
        try:
            child.wait(timeout=2)
        except (OSError, sm.subprocess.SubprocessError):
            sm.log.error("research_service_failed_spawn_reap_failed")

    def _spawn(self, process: ManagedProcess) -> int:
        sm = _facade()
        self._assert_foreign_observation()
        try:
            with sm.runtime_state_directory(
                self.runtime_state_root, create=True, native_data_root=self.data_root
            ):
                return self._spawn_owned_process(process)
        except (OSError, sm.RuntimeStateError) as exc:
            raise sm.ServiceManagerError(f"无法启动 {process.role} 服务") from exc

    def _spawn_owned_process(self, process: ManagedProcess) -> int:
        sm = _facade()
        log_path = self.log_root / f"{process.role}.log"
        environment = sm.os.environ.copy()
        if process.role == "web":
            manifest = self._read_install_manifest()
            service_cfg = self._read_resident_service_config()
            if "weknora_origin" in service_cfg and isinstance(service_cfg["weknora_origin"], str):
                if service_cfg["weknora_origin"].strip():
                    from ..knowledge_backend.configuration import checked_origin
                    from ..store import StoreError

                    try:
                        environment["RESEARCH_WEKNORA_ORIGIN"] = checked_origin(
                            service_cfg["weknora_origin"]
                        )
                    except StoreError:
                        sm.log.warning("research_service_knowledge_origin_invalid")
                        raise sm.ServiceManagerError(
                            "资料服务地址配置无效", code="knowledge_origin_invalid", role="web"
                        ) from None
            elif "weknora_origin" in manifest:
                from ..knowledge_backend.configuration import checked_origin
                from ..store import StoreError

                try:
                    environment["RESEARCH_WEKNORA_ORIGIN"] = checked_origin(
                        manifest["weknora_origin"]
                    )
                except StoreError:
                    sm.log.warning("research_service_knowledge_origin_invalid")
                    raise sm.ServiceManagerError(
                        "资料服务地址配置无效", code="knowledge_origin_invalid", role="web"
                    ) from None
            if service_cfg or (self.data_root.parent / "current").is_symlink():
                environment.setdefault(
                    "RESEARCH_RESIDENT_HOME", str(self.data_root.parent / "resident")
                )
                if "RESEARCH_CREDENTIAL_HOME" not in environment and sys.platform == "darwin":
                    real_home = self._real_user_home()
                    home_dir = self.data_root.parent.resolve()
                    is_live_home = (
                        real_home is not None
                        and home_dir == (real_home / ".research-workbench").resolve()
                    )
                    keychain_dir = (
                        (real_home / "Library/Keychains")
                        if is_live_home and real_home is not None
                        else (sm.Path.home() / "Library/Keychains")
                    )
                    if not is_live_home or not keychain_dir.is_dir():
                        cred_dir = home_dir / "credentials"
                        try:
                            cred_info = cred_dir.lstat()
                        except FileNotFoundError:
                            sm.os.mkdir(cred_dir, 0o700)
                            cred_info = cred_dir.lstat()
                        if (
                            stat.S_ISLNK(cred_info.st_mode)
                            or not stat.S_ISDIR(cred_info.st_mode)
                            or (
                                sm.os.name == "posix"
                                and (
                                    cred_info.st_uid != sm.os.getuid()
                                    or bool(cred_info.st_mode & 0o077)
                                )
                            )
                            or cred_dir.resolve() != cred_dir.absolute()
                        ):
                            sm.log.warning("research_service_credential_directory_unsafe")
                            raise sm.ServiceManagerError(
                                "凭据目录权限或类型不安全",
                                code="credential_directory_unsafe",
                                role=process.role,
                            )
                        environment["RESEARCH_CREDENTIAL_HOME"] = str(cred_dir)
        for key in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        ):
            value = environment.get(key)
            if value and sm.urlsplit(value).scheme.lower() not in {"http", "https"}:
                environment.pop(key, None)
        environment.update(
            {
                "RESEARCH_DATA_HOME": str(self.data_root),
                "RESEARCH_WEB_INTERNAL_URL": f"http://127.0.0.1:{self.web_port}",
                "PYTHONUNBUFFERED": "1",
            }
        )
        spawn_command: tuple[str, ...] | list[str] = process.command
        spawn_cwd = self.project_root
        spawn_env = environment
        popen_kwargs: dict[str, Any] = {
            "cwd": spawn_cwd,
            "env": spawn_env,
            "stdin": sm.subprocess.DEVNULL,
            "close_fds": True,
        }
        if sm.os.name == "nt":
            popen_kwargs["creationflags"] = getattr(
                sm.subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200
            )
        else:
            popen_kwargs["start_new_session"] = True
        try:
            stream = log_path.open("ab", buffering=0)
            try:
                log_identity = sm.os.fstat(stream.fileno())
                log_offset = stream.tell()
                child = sm.subprocess.Popen(
                    spawn_command,
                    stdout=stream,
                    stderr=sm.subprocess.STDOUT,
                    **popen_kwargs,
                )
                try:
                    self._record_attempt_spawn(process, child.pid, child=child)
                except Exception:
                    self._terminate_failed_spawn(child)
                    sm.log.error("research_service_spawn_registration_failed", role=process.role)
                    raise
                self._spawn_log_windows[(process.role, child.pid)] = (
                    log_identity.st_dev,
                    log_identity.st_ino,
                    log_offset,
                )
            finally:
                stream.close()
        except OSError as exc:
            sm.log.error("research_service_start_failed", role=process.role)
            raise sm.ServiceManagerError(
                f"{process.role}_process_exited: 无法启动 {process.role} 服务",
                code=f"{process.role}_process_exited",
                role=process.role,
            ) from exc
        try:
            self._write_state(process, child.pid)
        except sm.LifecycleLockError:
            self._terminate_failed_spawn(child)
            raise
        except Exception as exc:
            self._terminate_failed_spawn(child)
            sm.log.error("research_service_state_write_failed", role=process.role)
            raise sm.ServiceManagerError(
                f"{process.role}_state_write_failed: 无法记录 {process.role} 服务状态",
                code=f"{process.role}_state_write_failed",
                role=process.role,
            ) from exc
        sm.log.info("research_service_started", role=process.role, pid=child.pid)
        return child.pid

    def _ensure_startable(self, process: ManagedProcess) -> bool:
        sm = _facade()
        state = self._owned_state(process)
        if state is not None:
            return False
        if self._port_open(process.port):
            raise sm.ServiceManagerError(f"端口 {process.port} 已被非本项目进程占用，未执行启动")
        return True

    def _spawned_process_pending(self, process: ManagedProcess, pid: int) -> bool:
        """Allow the exact new launcher to finish exec/bind before ownership is final."""
        sm = _facade()
        try:
            state = self._probe_state(process)
            if state.state != "valid" or state.pid != pid or state.started_at is None:
                return False
            observed = sm.probe_process(pid)
            if (
                observed.state != "alive"
                or observed.issue is not None
                or observed.argv is None
                or observed.started_at is None
                or abs(observed.started_at - state.started_at) > sm.PROCESS_START_TOLERANCE_SECONDS
            ):
                return False
            launcher_args = process.command[1:]
            if not (
                sm.signature_matches_argv(launcher_args, observed.argv)
                or sm.signature_matches_argv(process.signature, observed.argv)
            ):
                return False
            listener = sm.listener_pids(process.port)
            return listener.state != "listening" or pid in listener.pids
        except (OSError, TypeError, ValueError, OverflowError, sm.ServiceManagerError):
            return False

    def _wait_for_ready(
        self,
        process: ManagedProcess,
        pid: int,
        *,
        timeout: float,
    ) -> ServiceProbe:
        sm = _facade()
        deadline = sm.time.monotonic() + timeout
        last_issue = f"{process.role}_not_ready"
        while True:
            self._assert_foreign_observation()
            probe = self._probe_service(process)
            if probe.ready and probe.pid == pid:
                self._assert_foreign_observation()
                return probe
            if (
                probe.process == "missing"
                or probe.state in {"missing", "stale"}
                or (
                    (probe.ownership != "owned" or probe.pid != pid)
                    and not self._spawned_process_pending(process, pid)
                )
            ):
                raise sm.ServiceManagerError(
                    f"{process.role}_process_exited: "
                    f"{process.role} 服务进程在就绪前退出或归属丢失",
                    code=f"{process.role}_process_exited",
                    role=process.role,
                )
            if probe.issues:
                last_issue = probe.issues[-1]
            if sm.time.monotonic() >= deadline:
                raise sm.ServiceManagerError(
                    f"{process.role}_health_timeout: "
                    f"{process.role} 服务健康检查超时（{last_issue}）",
                    code=f"{process.role}_health_timeout",
                    role=process.role,
                )
            sm.time.sleep(0.25)

    def _stop_transition_pending(
        self, process: ManagedProcess, pid: int, probe: ServiceProbe
    ) -> bool:
        """Wait for an already signalled PID and its listener to disappear."""
        sm = _facade()
        if probe.state == "stale" and probe.process == "missing":
            listener = sm.listener_pids(process.port)
            return listener.state == "unknown" or (
                listener.state == "listening" and listener.pids == (pid,)
            )
        if (
            probe.state == "valid"
            and probe.process in {"alive", "inaccessible"}
            and probe.port_state in {"closed", "unknown"}
        ):
            if self._spawned_process_pending(process, pid):
                return True
            try:
                state = self._probe_state(process)
                listener = sm.listener_pids(process.port)
                return (
                    state.state == "valid"
                    and state.pid == pid
                    and listener.state in {"closed", "unknown"}
                )
            except (OSError, TypeError, ValueError, sm.ServiceManagerError):
                return False
        return False

    def _graceful_stop_identity(self, process: ManagedProcess) -> _GracefulStopIdentity:
        """Capture read-only identity; this does not grant permission to signal."""
        sm = _facade()
        probe = self._probe_service(process)
        observed = sm.probe_process(probe.pid) if probe.pid is not None else None
        if (
            not self._is_owned_alive(probe)
            or probe.pid is None
            or observed is None
            or observed.issue is not None
            or observed.started_at is None
            or observed.argv is None
        ):
            raise sm.ServiceManagerError(
                "优雅停止的进程身份未确认", code="graceful_stop_identity_unverified"
            )
        return sm._GracefulStopIdentity(
            process.role, process.port, probe.pid, observed.started_at, observed.argv
        )

    def _graceful_stop_owned_once(
        self,
        process: ManagedProcess,
        identity: _GracefulStopIdentity,
        *,
        lease,
        persist_signal_intent,
        signal_already_attempted: bool,
        timeout: float = 10,
    ) -> None:
        """Private primitive, unused until a complete maintenance operator exists.

        Caller must hold the installation/lifecycle lease and complete admission,
        supervisor/operator locks, BirthFence and durable preservation journal.
        Persist intent before the signal; a crash in that interval is ambiguous
        and MUST resume with signal_already_attempted=True (never resend). This
        method never starts, rolls back, removes state, clears auth, or escalates.
        """
        sm = _facade()
        self._assert_installation_scope(lease)
        if (
            sm.os.name == "nt"
            or (process.role, process.port) != (identity.role, identity.port)
            or type(signal_already_attempted) is not bool
            or type(identity.pid) is not int
            or identity.pid <= 0
            or not math.isfinite(identity.started_at)
            or not 0 < timeout <= 90
        ):
            raise sm.ServiceManagerError(
                "优雅停止合同未确认", code="graceful_stop_identity_unverified"
            )

        def observed_retired():
            self._assert_installation_scope(lease)
            observed = sm.probe_process(identity.pid)
            listener = sm.listener_pids(identity.port)
            if listener.state not in {"closed", "listening"} or any(
                pid != identity.pid for pid in listener.pids
            ):
                raise sm.ServiceManagerError(
                    "优雅停止监听身份变化", code="graceful_stop_identity_changed"
                )
            if observed.state == "missing":
                return not listener.pids
            state = self._probe_state(process)
            if (
                observed.state != "alive"
                or observed.issue is not None
                or observed.started_at != identity.started_at
                or observed.argv != identity.argv
                or state.state != "valid"
                or state.pid != identity.pid
                or not sm.signature_matches_argv(state.signature, identity.argv)
                or state.started_at is None
                or abs(state.started_at - identity.started_at) > sm.PROCESS_START_TOLERANCE_SECONDS
            ):
                raise sm.ServiceManagerError(
                    "优雅停止进程身份变化", code="graceful_stop_identity_changed"
                )
            return False

        if observed_retired():
            return
        if not signal_already_attempted:
            persist_signal_intent()
            # The durable callback can take time. Recheck birth, command and
            # listener immediately before one single-PID SIGTERM.
            if observed_retired():
                return
            try:
                sm.os.kill(identity.pid, sm.signal.SIGTERM)
            except OSError as exc:
                sm.log.warning("research_service_graceful_signal_unconfirmed", role=process.role)
                raise sm.ServiceManagerError(
                    "停止信号未确认；保留已发送意图", code="graceful_stop_signal_unconfirmed"
                ) from exc
            sm.log.info("research_service_graceful_signal_once", role=process.role)
        deadline = sm.time.monotonic() + timeout
        while not observed_retired():
            if sm.time.monotonic() >= deadline:
                sm.log.warning("research_service_graceful_drain_pending", role=process.role)
                raise sm.ServiceManagerError(
                    "优雅停止仍在排空；保留维护事务", code="graceful_stop_pending"
                )
            sm.time.sleep(0.1)
        sm.log.info("research_service_graceful_retired", role=process.role)

    def _stop_owned_probe(self, process: ManagedProcess, probe: ServiceProbe) -> bool:
        sm = _facade()
        self._assert_foreign_observation()
        if not self._is_owned_alive(probe) or probe.pid is None:
            raise sm.ServiceManagerError(
                f"{process.role} 服务归属无法安全确认",
                code=f"{process.role}_ownership_unverified",
                role=process.role,
            )
        pid = probe.pid
        current = self._probe_service(process)
        if not self._is_owned_alive(current) or current.pid != pid:
            raise sm.ServiceManagerError(
                f"{process.role} 服务归属无法安全确认",
                code=f"{process.role}_ownership_unverified",
                role=process.role,
            )
        self._assert_foreign_observation()
        witness = self._foreign_started.get((process.role, pid))
        if witness is not None:
            witness["phase"] = "stopping"
        self._terminate_pid(pid, force=False)

        def own_listener_gone(current):
            if current.state != "stale" or current.process != "missing":
                return False
            state = self._probe_state(process)
            listener = sm.listener_pids(process.port)
            return (
                state.state == "valid"
                and state.pid == pid
                and sm.probe_process(pid).state == "missing"
                and listener.state in {"closed", "listening"}
                and pid not in listener.pids
            )

        deadline = sm.time.monotonic() + 10
        while sm.time.monotonic() < deadline:
            current = self._probe_service(process)
            if self._is_safe_absent(current) or own_listener_gone(current):
                break
            if not (
                self._is_owned_alive(current) and current.pid == pid
            ) and not self._stop_transition_pending(process, pid, current):
                raise sm.ServiceManagerError(
                    f"{process.role} 服务归属无法安全确认",
                    code=f"{process.role}_ownership_unverified",
                    role=process.role,
                )
            sm.time.sleep(0.1)
        else:
            current = self._probe_service(process)
            if not self._is_owned_alive(current) or current.pid != pid:
                raise sm.ServiceManagerError(
                    f"{process.role} 服务归属无法安全确认",
                    code=f"{process.role}_ownership_unverified",
                    role=process.role,
                )
            self._assert_foreign_observation()
            self._terminate_pid(pid, force=True)
            force_deadline = sm.time.monotonic() + (10 if sm.os.name == "nt" else 2)
            while sm.time.monotonic() < force_deadline:
                current = self._probe_service(process)
                if self._is_safe_absent(current) or own_listener_gone(current):
                    break
                if not (
                    self._is_owned_alive(current) and current.pid == pid
                ) and not self._stop_transition_pending(process, pid, current):
                    raise sm.ServiceManagerError(
                        f"{process.role} 服务归属无法安全确认",
                        code=f"{process.role}_ownership_unverified",
                        role=process.role,
                    )
                sm.time.sleep(0.1)
            else:
                raise sm.ServiceManagerError(
                    f"{process.role} 服务未能安全停止",
                    code=f"{process.role}_ownership_unverified",
                    role=process.role,
                )
        self._remove_exact_state(process, expected_pid=pid)
        sm.log.info("research_service_stopped", role=process.role, pid=pid)
        return True

    def _rollback_spawned(self, process: ManagedProcess, pid: int) -> None:
        sm = _facade()
        self._assert_foreign_observation()
        probe = self._probe_service(process)
        if self._is_owned_alive(probe) and probe.pid == pid:
            self._stop_owned_probe(process, probe)
        else:
            sm.log.warning("research_service_rollback_ownership_lost", role=process.role)

    def _spawn_and_wait(self, process: ManagedProcess) -> int:
        """Spawn one service and roll back only that exact PID if readiness fails."""
        sm = _facade()
        pid = self._spawn(process)
        try:
            self._record_attempt_spawn(process, pid)
        except Exception:
            witness = self._foreign_started.get((process.role, pid))
            if witness is not None:
                self._terminate_failed_spawn(witness["child"])
                witness["phase"] = "failed"
            raise
        try:
            self._wait_for_ready(process, pid, timeout=60)
        except Exception as exc:
            try:
                self._rollback_spawned(process, pid)
            except sm.ServiceManagerError:
                sm.log.error("research_service_rollback_failed", role=process.role)
            if self._confirmed_bind_failure(process, pid):
                code = f"{process.role}_bind_race"
                raise sm.ServiceManagerError(code, code=code, role=process.role) from exc
            raise
        self._spawn_log_windows.pop((process.role, pid), None)
        return pid

    def _record_attempt_spawn(self, process, pid, *, child=None):
        sm = _facade()
        if (
            self._active_spawn_attempt is not None
            and (process, pid) not in self._active_spawn_attempt
        ):
            self._active_spawn_attempt.append((process, pid))
        if not self._foreign_attempted:
            return
        if self._lifecycle_lease is None:
            raise sm.LifecycleLockError("lost", code="lifecycle_lock_ownership_lost")
        self._lifecycle_lease.assert_held()
        key = process.role, pid
        previous = self._foreign_started.get(key)
        if previous is not None:
            if child is not None and previous["child"] is not child:
                previous["invalid"] = True
                raise sm.ServiceManagerError(
                    "runtime_ownership_unknown", code="runtime_ownership_unknown"
                )
            self._assert_foreign_observation()
            return
        if child is None or child.pid != pid or self._foreign_scope is None:
            raise sm.ServiceManagerError(
                "runtime_ownership_unknown", code="runtime_ownership_unknown"
            )
        self._foreign_started[key] = {
            "child": child,
            "process": process,
            "lease": self._lifecycle_lease,
            "scope": self._foreign_scope,
            "record": None,
            "started": None,
            "facts": None,
            "phase": "pending",
            "invalid": False,
        }

    def _confirmed_bind_failure(self, process, pid):
        """Read only this launch's retained log window; never expose child text."""
        sm = _facade()
        window = self._spawn_log_windows.pop((process.role, pid), None)
        if window is None or sm.probe_process(pid).state != "missing":
            return False
        listener = sm.listener_pids(process.port)
        if listener.state != "listening" or not listener.pids:
            return False
        for owner in listener.pids:
            observed = sm.probe_process(owner)
            if (
                observed.state != "alive"
                or observed.issue
                or not observed.argv
                or not sm.listener_argv_is_foreign(
                    observed.argv, data_root=self.data_root, project_root=self.project_root
                )
            ):
                return False
        path = self.log_root / f"{process.role}.log"
        try:
            reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            initial = path.lstat()
            if path.is_symlink() or bool(getattr(initial, "st_file_attributes", 0) & reparse_flag):
                return False
            descriptor = sm.os.open(
                path,
                sm.os.O_RDONLY
                | getattr(sm.os, "O_NOFOLLOW", 0)
                | getattr(sm.os, "O_NONBLOCK", 0)
                | getattr(sm.os, "O_BINARY", 0),
            )
            with sm.os.fdopen(descriptor, "rb") as stream:
                before = sm.os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_nlink != 1
                    or (before.st_dev, before.st_ino) != window[:2]
                    or before.st_size < window[2]
                    or before.st_size - window[2] > 65536
                ):
                    return False
                stream.seek(window[2])
                payload = stream.read(65537).lower()
                after = path.lstat()
                if (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != (
                    before.st_dev,
                    before.st_ino,
                    before.st_size,
                    before.st_mtime_ns,
                ):
                    return False
            return b"eaddrinuse" in payload or (
                b"error while attempting to bind on address" in payload
                and b"address already in use" in payload
            )
        except OSError:
            sm.log.warning("research_bind_failure_evidence_unavailable", role=process.role)
            return False
