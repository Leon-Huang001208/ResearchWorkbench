"""Lifecycle lock scoping, fresh-root proof, and foreign-native ownership verification mixin."""

from __future__ import annotations

import logging
import os
import re
from contextlib import ExitStack

from ..runtime_endpoints import EndpointError
from ..runtime_mode import RuntimeModeError, _pin_posix_parents, _validate_posix_private_directory
from .common import ControlError

log = logging.getLogger("research_workbench_entrypoint.docker_runtime")


class DockerOwnershipMixin:
    """Locked lifecycle scopes, fresh-root pinning, and foreign listener verification."""

    def _locked_guard(self, operation, function):
        from app.research_web.control_origin import ControlOriginError
        from app.research_web.lifecycle_lock import LifecycleLock, LifecycleLockError

        def scoped():
            if self._root_scope is not None:
                return function()
            with ExitStack() as scope:
                self._root_scope = scope
                self._root_scope_lease = self._lifecycle_lease
                self._root_scope_controller = self
                self._foreign_scope = scope
                self._foreign_scope_lease = self._lifecycle_lease
                try:
                    return function()
                finally:
                    self._fresh_root = None
                    self._fresh_recovering = False
                    self._root_scope = None
                    self._root_scope_lease = None
                    self._root_scope_controller = None
                    self._foreign_scope = None
                    self._foreign_scope_lease = None
                    self._foreign_ledger = None
                    self._foreign_attempted = False

        def locked():
            try:
                if self._lifecycle_lease is not None:
                    self._lifecycle_lease.assert_held()
                    if self._lifecycle_lease.path != self.home / "run/lifecycle.lock":
                        raise ControlError("lifecycle_lock_ownership_lost")
                    if self._root_scope is None:
                        return function()
                    if (
                        self._root_scope_lease is not self._lifecycle_lease
                        or self._root_scope_controller is not self
                    ):
                        raise ControlError("lifecycle_lock_ownership_lost")
                    return scoped()
                with LifecycleLock(
                    self.home / "run/lifecycle.lock", self._pid_exists, trusted_root=self.home
                ) as lease:
                    self._lifecycle_lease = lease
                    try:
                        return scoped()
                    finally:
                        self._lifecycle_lease = None
            except (LifecycleLockError, ControlOriginError) as error:
                raise ControlError(error.code) from error

        return self._guard(operation, locked)

    @staticmethod
    def _root_identity(info):
        return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid

    def _fresh_listener_fact(self, port):
        from ..web_contract import listener_pids, probe_process

        observed = listener_pids(port)
        if observed.state == "closed" and not observed.issue:
            return (observed, ()) if not self._is_port_busy(port) else None
        if observed.state != "listening" or observed.issue or not observed.pids:
            return None
        processes = []
        for pid in observed.pids:
            process = probe_process(pid)
            if (
                process.state != "alive"
                or process.issue
                or not process.argv
                or process.started_at is None
                or any(str(self.data_dir) in argument for argument in process.argv)
            ):
                return None
            checked = probe_process(pid)
            if (
                checked.state != "alive"
                or checked.issue
                or checked.argv != process.argv
                or checked.started_at != process.started_at
            ):
                return None
            processes.append((pid, process.argv, process.started_at))
        return (observed, tuple(processes)) if listener_pids(port) == observed else None

    def _fresh_root_proven(self, *, missing=False):
        from app.research_web.lifecycle_lock import LifecycleLock, LifecycleLockError

        proof = self._fresh_root
        if (
            type(proof) is not dict
            or set(proof)
            != {
                "controller",
                "scope",
                "lease",
                "parent",
                "parent_identity",
                "mode",
                "listeners",
                "root",
                "root_identity",
                "allocating",
            }
            or type(self._root_scope) is not ExitStack
            or proof["scope"] is not self._root_scope
            or proof["controller"] is not self
            or self._root_scope_controller is not self
            or self._root_scope_lease is not self._lifecycle_lease
            or type(self._lifecycle_lease) is not LifecycleLock
            or proof["lease"] is not self._lifecycle_lease
            or self._lifecycle_lease.path != self.home / "run/lifecycle.lock"
        ):
            return False
        try:
            self._lifecycle_lease.assert_held()
            self._safe_home()
            if (
                self.store.read() != proof["mode"]
                or self._root_identity(os.fstat(proof["parent"])) != proof["parent_identity"]
                or self._root_identity(self.home.lstat()) != proof["parent_identity"]
            ):
                return False
            for role in ("web",):
                try:
                    (self.home / "run" / (role + ".json")).lstat()
                except FileNotFoundError:
                    continue
                return False
            if (
                self.endpoint_store.read("native") is not None
                or self.endpoint_store.read("docker") != self.endpoint_snapshot
            ):
                return False
            if missing:
                if proof["root"] is not None:
                    return False
                try:
                    self.data_dir.lstat()
                except FileNotFoundError:
                    pass
                else:
                    return False
            elif (
                proof["root"] is None
                or self._root_identity(os.fstat(proof["root"])) != proof["root_identity"]
                or self._root_identity(self.data_dir.lstat()) != proof["root_identity"]
            ):
                return False
            return all(
                self._fresh_listener_fact(port) == fact for port, fact in proof["listeners"].items()
            )
        except (OSError, RuntimeModeError, EndpointError, ControlError, LifecycleLockError):
            log.warning("docker_runtime code=docker_fresh_root_unverified")
            return False

    def _observe_missing_root(self, native_ports):
        """A call-local missing observation authorizes selection, never allocation."""
        from app.research_web.lifecycle_lock import LifecycleLock

        if self._fresh_root is not None:
            return self._fresh_root_proven(
                missing=type(self._fresh_root) is dict and self._fresh_root.get("root") is None
            )
        if (
            os.name != "posix"
            or type(self._root_scope) is not ExitStack
            or self._root_scope_controller is not self
            or self._root_scope_lease is not self._lifecycle_lease
            or type(self._lifecycle_lease) is not LifecycleLock
        ):
            return False
        self._lifecycle_lease.assert_held()
        self._safe_home()
        try:
            self.data_dir.lstat()
        except FileNotFoundError:
            pass
        else:
            return False
        if (
            self._containers()
            or self.endpoint_store.read("native")
            or self.endpoint_store.read("docker")
        ):
            return False
        parent = self._root_scope.enter_context(_pin_posix_parents(self.data_dir, node_only=True))
        _validate_posix_private_directory(os.fstat(parent))
        facts = {
            port: self._fresh_listener_fact(port)
            for port in dict.fromkeys((*native_ports, *self.ports, 8088))
        }
        if any(value is None for value in facts.values()):
            return False
        self._fresh_root = {
            "controller": self,
            "scope": self._root_scope,
            "lease": self._lifecycle_lease,
            "parent": parent,
            "parent_identity": self._root_identity(os.fstat(parent)),
            "mode": self.store.read(),
            "listeners": facts,
            "root": None,
            "root_identity": None,
            "allocating": False,
        }
        return self._fresh_root_proven(missing=True)

    def _native_selection_safe(self, native, report, *, create=False):
        from ..bootstrap import _running

        if report.get("ok") is True and _running(report):
            return False
        if report.get("ok") is not True and report.get("issues") != ["runtime_ownership_unknown"]:
            return False
        observed = self._observe_missing_root(native.ports)
        if not observed:
            if self._fresh_root is not None:
                return False
            try:
                self.data_dir.lstat()
            except FileNotFoundError:
                return False
            return report.get("ok") is True and not _running(report) and self._foreign_safe(native)
        if not self._fresh_root_proven(missing=self._fresh_root["root"] is None):
            return False
        if create and self._fresh_root["root"] is None:
            proof = self._fresh_root
            os.mkdir(self.data_dir.name, mode=0o700, dir_fd=proof["parent"])
            descriptor = os.open(
                self.data_dir.name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=proof["parent"],
            )
            self._root_scope.callback(os.close, descriptor)
            _validate_posix_private_directory(os.fstat(descriptor))
            proof["root"] = descriptor
            proof["root_identity"] = self._root_identity(os.fstat(descriptor))
            proof["allocating"] = True
            log.info("docker_runtime code=docker_fresh_root_created")
            return self._fresh_root_proven()
        return True

    def _foreign_safe(self, native=None):
        """Revalidate product listeners under this controller's actual lease."""
        from ..web_bootstrap import _foreign_native_listener_safe, _ForeignNativeLedger
        from ..web_contract import listener_pids

        if self._fresh_root is not None:
            return self._fresh_root_proven(missing=self._fresh_root["root"] is None)
        if self._foreign_attempted and self._foreign_ledger is None:
            return False
        if self._foreign_ledger is not None:
            proof = self._foreign_ledger
            if type(proof) is not _ForeignNativeLedger:
                return False
            port, listener = next(iter(proof.before[3].items()))
            if not proof.permits(self, self._foreign_scope, self._lifecycle_lease, port, listener):
                proof._invalidate()
                return False
            for role in ("web",):
                try:
                    (self.home / "run" / (role + ".json")).lstat()
                except FileNotFoundError:
                    continue
                except OSError:
                    proof._invalidate()
                    raise
                proof._invalidate()
                return False
            return True
        hint = getattr(native, "_foreign_hint", None) if native is not None else None
        ports = hint[0][3] if hint is not None else ()
        for port in ports:
            listener = listener_pids(port)
            if not _foreign_native_listener_safe(self.data_dir, port, listener, owner=self):
                return False
            if self._foreign_ledger._snapshot() != hint:
                self._foreign_ledger._invalidate()
                return False
        return True

    def _revalidate_missing_selection(self):
        if self._fresh_root is not None and type(self._fresh_root) is not dict:
            raise ControlError("docker_fresh_root_unverified")
        if (
            self._fresh_root is not None
            and self._fresh_root.get("root") is None
            and (not self._fresh_root_proven(missing=True) or self._containers())
        ):
            raise ControlError("docker_fresh_root_unverified")

    def _recover_fresh_failure(self, error, action):
        """Keep the initial fresh transaction error if its exact recovery refuses."""
        try:
            action()
        except (RuntimeError, RuntimeModeError, EndpointError, OSError) as recovery:
            if self._fresh_root is None and not self._foreign_attempted:
                raise
            code = getattr(recovery, "code", "control_origin_recovery_unverified")
            if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,95}", code):
                code = "control_origin_recovery_unverified"
            log.warning("docker_runtime code=%s", code)
            if isinstance(error, ControlError):
                raise ControlError(error.code, *error.related, code) from error
            error.add_note(code)
