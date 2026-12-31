"""State-file integrity, probe chain, and loopback HTTP readiness mixin."""

from __future__ import annotations

import json
import math
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._facade import _facade

if TYPE_CHECKING:
    from ..process_spec import ProcessSpec as ManagedProcess
    from ..service_diagnostics import ServiceProbe
    from .models import _ProcessFact, _StateFact, _WebReadiness


class StateProbingMixin:
    """Private directory preparation, state persistence, probing, and loopback HTTP checks."""

    _fresh_root_identity: tuple[int, int] | None

    def _prepare_private_directories(self, *, track_creation: bool = False) -> None:
        sm = _facade()
        try:
            with sm.runtime_state_directory(
                self.runtime_state_root, native_data_root=self.data_root
            ):
                pass
        except FileNotFoundError:
            pass  # A first launch creates private runtime state at the write boundary.
        except sm.RuntimeStateError as exc:
            raise sm.ServiceManagerError("Runtime 状态目录不安全") from exc
        for path in (self.data_root.parent, self.data_root, self.run_root, self.log_root):
            created = False
            existed = path.exists() or path.is_symlink()
            if path == self.data_root and track_creation:
                if self._lifecycle_lease is None:
                    raise sm.ServiceManagerError(
                        "lifecycle_lock_ownership_lost", code="lifecycle_lock_ownership_lost"
                    )
                self._lifecycle_lease.assert_held()
                try:
                    path.mkdir(parents=True, mode=0o700)
                    created = True
                except FileExistsError:
                    pass
            else:
                path.mkdir(parents=True, exist_ok=True, mode=0o700)
                created = not existed
            if sm.os.name == "nt" and created:
                from research_workbench_entrypoint._win_acl import (
                    WindowsAclError,
                    protect_windows_private_path,
                )

                try:
                    protect_windows_private_path(path, is_dir=True)
                except WindowsAclError as exc:
                    raise sm.ServiceManagerError(f"私有运行目录不安全：{path}") from exc
            identity = path.lstat()
            if sm._is_unsafe_private_directory(path, identity, platform_name=sm.os.name):
                raise sm.ServiceManagerError(f"私有运行目录不安全：{path}")
            if sm.os.name == "nt" and path in (self.data_root.parent, self.data_root):
                from research_workbench_entrypoint._win_acl import (
                    WindowsAclError,
                    validate_windows_private_path,
                )

                try:
                    validate_windows_private_path(path, is_dir=True)
                except WindowsAclError as exc:
                    raise sm.ServiceManagerError(f"私有运行目录不安全：{path}") from exc
            if created and path == self.data_root and track_creation:
                self._fresh_root_identity = identity.st_dev, identity.st_ino

    def _state_path(self, role: str) -> Path:
        return self.run_root / f"{role}.json"

    @staticmethod
    def _fingerprint(command: tuple[str, ...] | list[str]) -> str:
        sm = _facade()
        payload = json.dumps(list(command), ensure_ascii=False, separators=(",", ":"))
        return sm.hashlib.sha256(payload.encode()).hexdigest()

    def _write_state(self, process: ManagedProcess, pid: int) -> None:
        sm = _facade()
        self._assert_foreign_observation()
        payload = {
            "version": 1,
            "role": process.role,
            "pid": pid,
            "port": process.port,
            "started_at": sm.time.time(),
            "project_root": str(self.project_root),
            "data_root": str(self.data_root),
            "command": list(process.command),
            "fingerprint": self._fingerprint(process.command),
            "signature": list(process.signature),
        }
        fd, name = sm.tempfile.mkstemp(prefix=f"{process.role}-", dir=self.run_root)
        witness = self._foreign_started.get((process.role, pid))
        try:
            retained = sm.os.dup(fd) if witness is not None else None
            if retained is not None:
                self._foreign_scope.callback(sm.os.close, retained)
        except OSError:
            sm.os.close(fd)
            sm.Path(name).unlink(missing_ok=True)
            raise
        try:
            with sm.os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.flush()
                sm.os.fsync(stream.fileno())
            sm.os.chmod(name, 0o600)
            sm.os.replace(name, self._state_path(process.role))
            if witness is not None and retained is not None:
                from research_workbench_entrypoint.runtime_mode import _validate_posix_private_file

                opened = sm.os.fstat(retained)
                _validate_posix_private_file(opened)
                identity = self._foreign_ledger._identity(opened, file=True)
                if (
                    self._foreign_ledger._identity(
                        self._state_path(process.role).lstat(), file=True
                    )
                    != identity
                ):
                    raise sm.ServiceManagerError(
                        "runtime_ownership_unknown", code="runtime_ownership_unknown"
                    )
                witness["record"] = retained, identity
        except OSError as exc:
            sm.Path(name).unlink(missing_ok=True)
            raise sm.ServiceManagerError("无法写入服务状态") from exc

    def _read_state(self, process: ManagedProcess) -> dict[str, Any] | None:
        sm = _facade()
        path = self._state_path(process.role)
        if not path.exists():
            return None
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, TypeError, json.JSONDecodeError) as exc:
            sm.log.warning("research_service_state_invalid", role=process.role)
            raise sm.ServiceManagerError(f"{process.role} 服务状态无法安全确认") from exc
        valid = (
            state.get("version") == 1
            and state.get("role") == process.role
            and state.get("port") == process.port
            and state.get("project_root") == str(self.project_root)
            and state.get("data_root") == str(self.data_root)
            and isinstance(state.get("command"), list)
            and state.get("fingerprint") == self._fingerprint(state["command"])
            and state.get("signature") == list(process.signature)
            and isinstance(state.get("pid"), int)
            and state["pid"] > 1
        )
        if valid:
            return state
        pid = state.get("pid")
        if isinstance(pid, int) and pid > 1 and not self._pid_exists(pid):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                raise sm.ServiceManagerError(f"{process.role} 过期服务状态无法清理") from exc
            sm.log.info("research_service_stale_state_removed", role=process.role, pid=pid)
            return None
        sm.log.warning("research_service_state_invalid", role=process.role)
        raise sm.ServiceManagerError(f"{process.role} 服务状态无法安全确认")

    def _probe_state(self, process: ManagedProcess) -> _StateFact:
        """Read one bounded state file without repairing or otherwise mutating it."""
        sm = _facade()
        path = self._state_path(process.role)
        fact = sm.read_private_json(
            path,
            trusted_root=self.data_root.parent,
            max_bytes=sm.STATE_LIMIT_BYTES,
        )
        if fact.state == "missing":
            return sm._StateFact("missing", None, (), ())
        if fact.state != "valid":
            return sm._StateFact("invalid", None, (), (f"{process.role}_state_invalid",))
        value = fact.value

        safe_pid = (
            value.get("pid")
            if type(value) is dict
            and type(value.get("pid")) is int
            and 2 <= value["pid"] <= (2**31) - 1
            else None
        )
        if type(value) is not dict or set(value) != sm.STATE_KEYS:
            return sm._StateFact("invalid", safe_pid, (), (f"{process.role}_state_invalid",))
        command = value.get("command")
        signature = value.get("signature")
        strings = (
            command,
            signature,
            [value.get("role"), value.get("project_root"), value.get("data_root")],
        )
        bounded = all(
            type(items) is list
            and items
            and all(
                type(item) is str and item and len(item) <= sm.MAX_STATE_STRING_LENGTH
                for item in items
            )
            for items in strings
        )
        valid = (
            bounded
            and type(value.get("version")) is int
            and value["version"] == 1
            and value["role"] == process.role
            and safe_pid is not None
            and type(value.get("port")) is int
            and value["port"] == process.port
            and (
                (
                    type(value.get("started_at")) is int
                    and 0 <= value["started_at"] <= 253_402_300_799
                )
                or (
                    type(value.get("started_at")) is float
                    and math.isfinite(value["started_at"])
                    and 0 <= value["started_at"] <= 253_402_300_799
                )
            )
            and value["project_root"] == str(self.project_root)
            and value["data_root"] == str(self.data_root)
            and isinstance(command, list)
            and len(command) <= 64
            and isinstance(signature, list)
            and len(signature) <= 8
            and value.get("fingerprint") == self._fingerprint(command)
            and signature == list(process.signature)
        )
        if not valid or not isinstance(signature, list):
            return sm._StateFact("invalid", safe_pid, (), (f"{process.role}_state_invalid",))
        return sm._StateFact(
            "valid",
            safe_pid,
            tuple(signature),
            (),
            float(value["started_at"]),
        )

    def _probe_pid_and_ownership(
        self, process: ManagedProcess, state: _StateFact
    ) -> tuple[_StateFact, _ProcessFact]:
        """Classify PID presence and command ownership without lifecycle actions."""
        sm = _facade()
        role = process.role
        if state.pid is None:
            process_state = "missing" if state.state == "missing" else "inaccessible"
            return state, sm._ProcessFact(process_state, "unknown", None, ())
        observed = sm.probe_process(state.pid)
        if state.state != "valid":
            issue = (
                f"{role}_state_invalid_live_pid"
                if observed.state != "missing"
                else f"{role}_state_invalid"
            )
            return (
                sm._StateFact("invalid", state.pid, (), (issue,)),
                sm._ProcessFact(observed.state, "unknown", None, ()),
            )
        if observed.state == "missing":
            return (
                sm._StateFact("stale", state.pid, state.signature, (f"{role}_state_stale",)),
                sm._ProcessFact("missing", "unknown", None, ()),
            )
        if observed.state == "inaccessible" or not observed.command_line:
            return state, sm._ProcessFact(
                "inaccessible",
                "unknown",
                None,
                (f"{role}_process_inaccessible",),
            )
        if (
            observed.issue is not None
            or observed.argv is None
            or observed.started_at is None
            or state.started_at is None
        ):
            return state, sm._ProcessFact(
                "alive",
                "unknown",
                None,
                (f"{role}_process_identity_unavailable",),
            )
        if not sm.signature_matches_argv(state.signature, observed.argv):
            return state, sm._ProcessFact("alive", "foreign", None, (f"{role}_pid_foreign",))
        if abs(observed.started_at - state.started_at) > sm.PROCESS_START_TOLERANCE_SECONDS:
            return state, sm._ProcessFact("alive", "foreign", None, (f"{role}_pid_reused",))
        return state, sm._ProcessFact("alive", "owned", state.pid, ())

    def _protocol_health(self, process: ManagedProcess) -> _WebReadiness:
        del process
        return self._web_ready()

    def _probe_service(self, process: ManagedProcess) -> ServiceProbe:
        """Build the ordered state-to-protocol fact chain for one service."""
        sm = _facade()
        try:
            state = self._probe_state(process)
        except (
            OSError,
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
            sm.ServiceManagerError,
        ):
            state = sm._StateFact("invalid", None, (), (f"{process.role}_state_probe_failed",))
        try:
            state, observed = self._probe_pid_and_ownership(process, state)
        except (
            OSError,
            TypeError,
            ValueError,
            OverflowError,
            sm.ServiceManagerError,
            sm.subprocess.SubprocessError,
        ):
            observed = sm._ProcessFact(
                "inaccessible",
                "unknown",
                None,
                (f"{process.role}_process_probe_failed",),
            )
        try:
            listener = sm.listener_pids(process.port)
        except (
            OSError,
            TypeError,
            ValueError,
            OverflowError,
            sm.ServiceManagerError,
            sm.subprocess.SubprocessError,
        ):
            listener = sm.ListenerFact("unknown", (), "listener_probe_failed")
        issues = [*state.issues, *observed.issues]
        protocol = "not_run"
        ready = False
        if listener.state == "unknown":
            if observed.ownership == "owned":
                observed = sm._ProcessFact("alive", "unknown", None, observed.issues)
            issues.append(f"{process.role}_listener_probe_failed")
        elif (
            listener.state == "listening"
            and observed.ownership == "owned"
            and observed.pid not in listener.pids
        ):
            observed = sm._ProcessFact("alive", "foreign", None, observed.issues)
            issues.append(f"{process.role}_port_owner_mismatch")
        elif listener.state == "listening" and observed.ownership != "owned":
            invalid_port_issue = f"{process.role}_state_invalid_port_listening"
            if state.state == "invalid" and invalid_port_issue not in issues:
                issues.append(invalid_port_issue)
            issues.append(f"{process.role}_port_in_use_unknown")
        elif listener.state == "closed" and observed.ownership == "owned":
            issues.append(f"{process.role}_port_closed")
        if (
            observed.process == "alive"
            and observed.ownership == "owned"
            and listener.state == "listening"
            and observed.pid in listener.pids
        ):
            try:
                health = self._protocol_health(process)
                ready = bool(health)
                protocol = "passed" if ready else "failed"
                if not ready:
                    if isinstance(health, sm._WebReadiness):
                        issues.extend(health.issues)
                    else:
                        issues.append("web_runtime_api_failed")
            except (OSError, TypeError, ValueError, sm.ServiceManagerError):
                protocol = "failed"
                issues.append(f"{process.role}_protocol_probe_failed")
        return sm.ServiceProbe(
            role=process.role,
            port=process.port,
            state=state.state,
            process=observed.process,
            ownership=observed.ownership,
            port_state=listener.state,
            protocol=protocol,
            ready=ready,
            pid=observed.pid,
            issues=tuple(dict.fromkeys(issues)),
        )

    def _service_probes(self) -> tuple[ServiceProbe, ...]:
        sm = _facade()
        if self._endpoint_error:
            raise sm.ServiceManagerError(self._endpoint_error, code=self._endpoint_error)
        return tuple(self._probe_service(process) for process in self._processes())

    @staticmethod
    def _port_open(port: int) -> bool:
        sm = _facade()
        with sm.socket.socket(sm.socket.AF_INET, sm.socket.SOCK_STREAM) as sock:
            sock.settimeout(0.25)
            return sock.connect_ex(("127.0.0.1", port)) == 0

    @staticmethod
    def _text_request(
        port: int,
        path: str,
        *,
        max_bytes: int,
    ) -> tuple[int, str | None, str]:
        """Read one bounded direct-loopback response without proxy mediation."""
        sm = _facade()
        if max_bytes <= 0 or max_bytes > sm.MAX_HTTP_BODY_BYTES:
            raise sm.ServiceManagerError("本地服务响应无效")
        connection = sm.http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            connection.request("GET", path, body=None, headers={})
            response = connection.getresponse()
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise ValueError("response too large")
            return response.status, response.getheader("Content-Type"), raw.decode("utf-8")
        except (
            OSError,
            ValueError,
            UnicodeError,
            sm.http.client.HTTPException,
        ) as exc:
            raise sm.ServiceManagerError("本地服务响应无效") from exc
        finally:
            try:
                connection.close()
            except (OSError, sm.http.client.HTTPException):
                sm.log.warning("research_loopback_connection_close_failed")

    @staticmethod
    def _json_request(
        port: int,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        sm = _facade()
        connection = sm.http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        body = json.dumps(payload).encode() if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        headers.update(extra_headers or {})
        request_succeeded = False
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            if response.status < 200 or response.status >= 300:
                raise ValueError("unexpected response status")
            content_type = sm.WebServiceManager._media_type(response.getheader("Content-Type"))
            structured_json = (
                content_type.startswith("application/")
                and len(content_type) > len("application/+json")
                and content_type.endswith("+json")
            )
            if content_type != "application/json" and not structured_json:
                raise ValueError("unexpected response content type")
            raw = response.read(sm.MAX_HTTP_BODY_BYTES + 1)
            if len(raw) > sm.MAX_HTTP_BODY_BYTES:
                raise ValueError("response too large")
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise TypeError("response is not a JSON object")
            request_succeeded = True
            return value
        except (
            OSError,
            UnicodeError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
            sm.http.client.HTTPException,
        ) as exc:
            raise sm.ServiceManagerError("本地服务尚未就绪") from exc
        finally:
            try:
                connection.close()
            except (OSError, sm.http.client.HTTPException) as exc:
                if not request_succeeded:
                    sm.log.warning(
                        "research_loopback_connection_close_failed",
                        error_type=type(exc).__name__,
                    )
                else:
                    raise sm.ServiceManagerError("本地服务尚未就绪") from exc

    @staticmethod
    def _media_type(value: str | None) -> str:
        return (value or "").split(";", 1)[0].strip().lower()

    def _web_ready(self) -> _WebReadiness:
        """Require Runtime projection, product shell, and primary module asset."""
        sm = _facade()
        issues: list[str] = []
        try:
            status, content_type, body = self._text_request(
                self.web_port,
                "/api/research/runtime",
                max_bytes=sm.CONTROL_JSON_MAX_BYTES,
            )
            value = json.loads(body)
            if (
                status < 200
                or status >= 300
                or self._media_type(content_type) != "application/json"
                or type(value) is not dict
                or value.get("connected") is not True
                or value.get("health_check_passed") is not True
            ):
                raise ValueError("runtime projection not ready")
        except (
            OSError,
            TypeError,
            ValueError,
            UnicodeError,
            sm.ServiceManagerError,
        ):
            issues.append("web_runtime_api_failed")
        try:
            status, content_type, body = self._text_request(
                self.web_port,
                "/",
                max_bytes=sm.WEB_TEXT_MAX_BYTES,
            )
            if (
                status != 200
                or self._media_type(content_type) != "text/html"
                or sm.WEB_ROOT_MARKER not in body
            ):
                raise ValueError("root shell not ready")
        except (
            OSError,
            TypeError,
            ValueError,
            UnicodeError,
            sm.ServiceManagerError,
        ):
            issues.append("web_root_failed")
        try:
            status, content_type, body = self._text_request(
                self.web_port,
                "/static/app.mjs",
                max_bytes=sm.WEB_TEXT_MAX_BYTES,
            )
            if (
                status != 200
                or self._media_type(content_type)
                not in {"application/javascript", "text/javascript"}
                or sm.WEB_STATIC_MARKER not in body
            ):
                raise ValueError("static module not ready")
        except (
            OSError,
            TypeError,
            ValueError,
            UnicodeError,
            sm.ServiceManagerError,
        ):
            issues.append("web_static_asset_failed")
        stable_issues = tuple(dict.fromkeys(issues))
        return sm._WebReadiness(not stable_issues, stable_issues)

    def _web_healthy(self) -> bool:
        """Compatibility predicate backed by complete product readiness."""
        return self._web_ready().ready

    @staticmethod
    def _wait(check, timeout: float) -> bool:
        sm = _facade()
        deadline = sm.time.monotonic() + timeout
        while sm.time.monotonic() < deadline:
            if check():
                return True
            sm.time.sleep(0.25)
        return False

    @staticmethod
    def _probe_refusal_code(probe: ServiceProbe) -> str:
        preferred = (
            f"{probe.role}_state_invalid_live_pid",
            f"{probe.role}_state_invalid_port_listening",
            f"{probe.role}_pid_foreign",
            f"{probe.role}_pid_reused",
            f"{probe.role}_port_owner_mismatch",
            f"{probe.role}_port_in_use_unknown",
            f"{probe.role}_process_identity_unavailable",
            f"{probe.role}_process_inaccessible",
            f"{probe.role}_listener_probe_failed",
        )
        for code in preferred:
            if code in probe.issues:
                return code
        return f"{probe.role}_ownership_unverified"

    @staticmethod
    def _is_owned_alive(probe: ServiceProbe) -> bool:
        return (
            probe.state == "valid"
            and probe.process == "alive"
            and probe.ownership == "owned"
            and type(probe.pid) is int
            and probe.pid > 1
        )

    @staticmethod
    def _is_safe_absent(probe: ServiceProbe) -> bool:
        if probe.port_state != "closed":
            return False
        if probe.state == "missing":
            return probe.process == "missing"
        if probe.state == "stale":
            return probe.process == "missing"
        if probe.state == "invalid":
            return f"{probe.role}_state_invalid_live_pid" not in probe.issues and probe.process in {
                "missing",
                "inaccessible",
            }
        return False

    def _probe_action(self, probe: ServiceProbe) -> str:
        sm = _facade()
        if probe.ready and self._is_owned_alive(probe) and probe.port_state == "listening":
            return "ready"
        if self._is_owned_alive(probe):
            return "owned_unhealthy"
        if self._is_safe_absent(probe):
            return probe.state
        code = self._probe_refusal_code(probe)
        raise sm.ServiceManagerError(
            f"{code}: {probe.role} 服务归属无法安全确认，拒绝生命周期操作",
            code=code,
            role=probe.role,
        )

    def _probe_stop_action(self, probe: ServiceProbe) -> str:
        if probe.state == "missing" and probe.process == "missing":
            return "missing"
        if probe.state == "stale" and probe.process == "missing":
            process = next(item for item in self._processes() if item.role == probe.role)
            state, observed = self._probe_pid_and_ownership(process, self._probe_state(process))
            if state.state == "stale" and observed.process == "missing":
                return "stale"
        return self._probe_action(probe)

    @staticmethod
    def _state_file_identity(path: Path) -> tuple[int, int, int]:
        sm = _facade()
        identity = path.lstat()
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if (
            path.is_symlink()
            or bool(getattr(identity, "st_file_attributes", 0) & reparse_flag)
            or not stat.S_ISREG(identity.st_mode)
            or identity.st_nlink != 1
            or identity.st_size > sm.STATE_LIMIT_BYTES
        ):
            raise OSError("unsafe state identity")
        return identity.st_dev, identity.st_ino, identity.st_size

    def _remove_exact_state(self, process: ManagedProcess, *, expected_pid: int) -> None:
        sm = _facade()
        self._assert_foreign_observation()
        path = self._state_path(process.role)
        try:
            before = self._state_file_identity(path)
            state = self._probe_state(process)
            after = self._state_file_identity(path)
            if state.state != "valid" or state.pid != expected_pid or before != after:
                raise OSError("state changed")
            path.unlink()
            witness = self._foreign_started.get((process.role, expected_pid))
            if witness is not None:
                witness["phase"] = "stopped"
        except (OSError, sm.ServiceManagerError) as exc:
            raise sm.ServiceManagerError(
                f"{process.role} 服务状态归属无法安全确认",
                code=f"{process.role}_ownership_unverified",
                role=process.role,
            ) from exc

    def _quarantine_invalid_state(
        self,
        process: ManagedProcess,
        *,
        platform_name: str | None = None,
    ) -> None:
        """Move one exact invalid state into one bounded private diagnostic copy."""
        sm = _facade()
        source = self._state_path(process.role)
        quarantine = self.run_root / f"{process.role}.invalid.json"
        platform_name = platform_name or sm.os.name
        try:
            before = self._state_file_identity(source)
            flags = (
                sm.os.O_RDONLY | getattr(sm.os, "O_NONBLOCK", 0) | getattr(sm.os, "O_NOFOLLOW", 0)
            )
            handle = sm.os.open(source, flags)
            try:
                opened = sm.os.fstat(handle)
                raw = sm.os.read(handle, sm.STATE_LIMIT_BYTES + 1)
            finally:
                sm.os.close(handle)
            after = self._state_file_identity(source)
            if (
                (opened.st_dev, opened.st_ino, opened.st_size) != before
                or after != before
                or len(raw) > sm.STATE_LIMIT_BYTES
            ):
                raise OSError("state changed")
            if platform_name != "nt":
                sm.os.chmod(source, 0o600)
            if self._state_file_identity(source) != before:
                raise OSError("state changed")
            sm.os.replace(source, quarantine)
            sm._fsync_directory(self.run_root, platform_name=platform_name)
            sm.log.warning("research_service_state_quarantined", role=process.role)
        except OSError as exc:
            raise sm.ServiceManagerError(
                f"{process.role} 服务状态无法安全隔离",
                code=f"{process.role}_ownership_unverified",
                role=process.role,
            ) from exc

    def _normalize_absent_probe(
        self,
        process: ManagedProcess,
        probe: ServiceProbe,
        *,
        clear_runtime_auth: bool = False,
    ) -> None:
        del clear_runtime_auth
        sm = _facade()
        self._assert_foreign_observation()
        if probe.state == "missing":
            return
        if probe.state == "invalid":
            self._quarantine_invalid_state(process)
            return
        if probe.state == "stale":
            state = self._probe_state(process)
            if state.state != "valid" or state.pid is None:
                raise sm.ServiceManagerError(
                    f"{process.role} 服务状态归属无法安全确认",
                    code=f"{process.role}_ownership_unverified",
                    role=process.role,
                )
            self._remove_exact_state(process, expected_pid=state.pid)
            sm.log.info("research_service_stale_state_removed", role=process.role, pid=state.pid)
