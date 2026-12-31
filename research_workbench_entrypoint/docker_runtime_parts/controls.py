"""Control-origin preparation, guest preparer inspection, candidate rollback, and repair mixin."""

from __future__ import annotations

import json
import logging
from uuid import uuid4

from ..runtime_mode import _read_bytes, _same_identity, _unique_object
from .common import _ID, _PREPARER_FORMAT, ControlError, _tmpfs_options

log = logging.getLogger("research_workbench_entrypoint.docker_runtime")


class DockerControlOriginMixin:
    """Control-origin host rebinding, portless guest preparer, and candidate rollback."""

    def _control_quiescent(self):
        from ..bootstrap import NativeRuntime, _running

        native_runtime = NativeRuntime(self.project_root, self.home)
        native = native_runtime.status()
        if self._fresh_root is not None:
            return (
                self._fresh_root_proven()
                and (self._fresh_root["allocating"] or self._fresh_recovering)
                and (
                    native.get("issues") == ["runtime_ownership_unknown"]
                    or native.get("ok") is True
                    and not _running(native)
                )
                and not self._containers()
            )
        return (
            native.get("ok") is True
            and not _running(native)
            and self._foreign_safe(native_runtime)
            and not any(item["running"] for item in self._containers())
        )

    def _commit_candidate(self):
        if self._pending_start is not None:
            transaction, _previous, _published, _ports = self._pending_start
            if transaction is not None:
                transaction.commit()
            self._pending_start = None

    def _abort_candidate(self):
        self._rollback_created()
        self._rollback_started()
        self._fresh_recovering = self._fresh_root is not None
        if self._pending_start is not None:
            transaction, previous, published, ports = self._pending_start
            if not self._control_quiescent():
                raise ControlError("control_origin_recovery_unverified")
            self.endpoint_snapshot = self.endpoint_store.restore(
                "docker", previous, expected=published
            )
            if transaction is not None:
                transaction.rollback()
            self._pending_start = None
            self.ports = ports

    def _prepare_control_origin(self, image_id):
        """Only existing paired host records are eligible for host rebinding."""
        from app.research_web.control_origin import ControlOriginTransaction

        if self._foreign_attempted and not self._foreign_safe():
            raise ControlError("runtime_ownership_unknown")
        raws = []
        identities = []
        for name in ("datahub.json", "mcp-runtime.json"):
            try:
                raw, identity = _read_bytes(self.data_dir / ".control" / name)
                raws.append(raw)
                identities.append(identity)
            except FileNotFoundError:
                raws.append(None)
                identities.append(None)
        if raws == [None, None]:
            return None
        try:
            previous = json.loads(
                next(raw for raw in raws if raw is not None), object_pairs_hook=_unique_object
            )["url"]
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ControlError("control_origin_schema") from None
        native = self.endpoint_store.read("native")
        allowed = {"http://127.0.0.1:8088"}
        if native is not None:
            allowed.add(f"http://127.0.0.1:{native.web_port}")
        if not isinstance(previous, str) or previous not in allowed:
            raise ControlError("control_origin_unverified")
        if any(raw is None for raw in raws):
            self._prepare_missing_controls(image_id, previous)
            for name, original, identity in zip(
                ("datahub.json", "mcp-runtime.json"), raws, identities
            ):
                current, after = _read_bytes(self.data_dir / ".control" / name)
                if original is not None and (
                    current != original or not _same_identity(identity, after)
                ):
                    raise ControlError("control_origin_recovery_unverified")
        transaction = ControlOriginTransaction(
            self.data_dir, previous, "http://127.0.0.1:8088", quiescent=self._control_quiescent
        )
        transaction.prepare()
        return transaction

    def _inspect_preparer(self, identity, image_id, launch, origin):
        value = self._json(
            ["docker", "container", "inspect", "--format", _PREPARER_FORMAT, identity],
            "docker_prepare_ownership_unknown",
        )
        expected = {
            "id": identity,
            "image": image_id,
            "installation": self.installation_id,
            "launch": launch,
            "runtime": "control-preparer",
            "entrypoint": ["/opt/rwb/venv/bin/python"],
            "command": [
                "/opt/rwb/docker/supervisor.py",
                "--prepare-controls-only",
                "--previous-origin",
                origin,
            ],
        }
        if (
            not isinstance(value, dict)
            or any(value.get(key) != item for key, item in expected.items())
            or type(value.get("running")) is not bool
            or type(value.get("exit_code")) is not int
            or value.get("state") not in {"created", "running", "exited", "dead"}
            or value.get("ports") not in ({}, None)
        ):
            raise ControlError("docker_prepare_ownership_unknown")
        mounts = value.get("mounts")
        if not isinstance(mounts, list) or not all(
            isinstance(item, dict)
            and all(isinstance(item.get(key), str) for key in ("Source", "Destination", "Type"))
            and item.get("RW") is True
            for item in mounts
        ):
            raise ControlError("docker_prepare_ownership_unknown")
        paths = ("/state", "/run/rwb-secrets", "/tmp", "/home/rwb")
        expected_bind = (str(self.data_dir), "/data/research-web", "bind")
        expected_mounts = {expected_bind, *(("", name, "tmpfs") for name in paths)}
        actual = {
            (item.get("Source"), item.get("Destination"), item.get("Type")) for item in mounts
        }
        if (
            len(mounts) != len(actual)
            or expected_bind not in actual
            or not actual.issubset(expected_mounts)
        ):
            raise ControlError("docker_prepare_ownership_unknown")
        tmpfs = value.get("tmpfs")
        if not isinstance(tmpfs, dict) or set(tmpfs) != set(paths):
            raise ControlError("docker_prepare_ownership_unknown")
        try:
            expected_options = _tmpfs_options("rw,nosuid,nodev,uid=10001,gid=10001,mode=700")
            if any(_tmpfs_options(tmpfs[name]) != expected_options for name in paths):
                raise ControlError("docker_prepare_ownership_unknown")
        except ControlError:
            raise ControlError("docker_prepare_ownership_unknown") from None
        return value

    def _prepare_missing_controls(self, image_id, origin):
        """Run fixed creators in an owned, portless guest; never mount credentials."""
        if not self._control_quiescent():
            raise ControlError("control_origin_not_quiescent")
        launch = uuid4().hex
        identity = None
        command = [
            "docker",
            "create",
            "--read-only",
            "--user",
            "10001:10001",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--label",
            "io.research-workbench.installation=" + self.installation_id,
            "--label",
            "io.research-workbench.runtime=control-preparer",
            "--label",
            "io.research-workbench.launch=" + launch,
            "--mount",
            f"type=bind,source={self.data_dir},target=/data/research-web",
        ]
        for path in ("/state", "/run/rwb-secrets", "/tmp", "/home/rwb"):
            command.extend(("--tmpfs", path + ":rw,nosuid,nodev,uid=10001,gid=10001,mode=700"))
        command.extend(
            (
                "--entrypoint",
                "/opt/rwb/venv/bin/python",
                image_id,
                "/opt/rwb/docker/supervisor.py",
                "--prepare-controls-only",
                "--previous-origin",
                origin,
            )
        )

        def cleanup():
            checked = self._inspect_preparer(identity, image_id, launch, origin)
            if checked["running"]:
                self._call(
                    ["docker", "stop", "--time", "5", identity],
                    "docker_prepare_stop_failed",
                    timeout=10,
                )
                checked = self._inspect_preparer(identity, image_id, launch, origin)
            if checked["running"]:
                raise ControlError("docker_prepare_cleanup_unverified")
            self._call(["docker", "rm", identity], "docker_prepare_cleanup_failed")
            remaining = self._call(
                [
                    "docker",
                    "ps",
                    "--all",
                    "--no-trunc",
                    "--filter",
                    "label=io.research-workbench.launch=" + launch,
                    "--format",
                    "{{.ID}}",
                ],
                "docker_prepare_cleanup_unverified",
            ).stdout.strip()
            if remaining:
                raise ControlError("docker_prepare_cleanup_unverified")

        try:
            raw = self._call(command, "docker_prepare_create_failed", image=image_id).stdout.strip()
            if not _ID.fullmatch(raw):
                raise ControlError("docker_prepare_ownership_unknown")
            identity = raw
            self._inspect_preparer(identity, image_id, launch, origin)
            self._call(
                ["docker", "start", "--attach", identity],
                "control_origin_prepare_failed",
                timeout=60,
            )
            checked = self._inspect_preparer(identity, image_id, launch, origin)
            if checked["running"] or checked["state"] != "exited" or checked["exit_code"] != 0:
                raise ControlError("control_origin_prepare_failed")
        except (ControlError, OSError) as error:
            original = error.code if isinstance(error, ControlError) else "docker_io"
            try:
                if identity is None:
                    found = self._call(
                        [
                            "docker",
                            "ps",
                            "--all",
                            "--no-trunc",
                            "--filter",
                            "label=io.research-workbench.launch=" + launch,
                            "--format",
                            "{{.ID}}",
                        ],
                        "docker_prepare_cleanup_unverified",
                    ).stdout.splitlines()
                    if len(found) > 1 or any(not _ID.fullmatch(item) for item in found):
                        raise ControlError("docker_prepare_cleanup_unverified")
                    identity = found[0] if found else None
                if identity is not None:
                    cleanup()
            except (ControlError, OSError):
                raise ControlError(original, "docker_prepare_cleanup_unverified") from error
            raise
        cleanup()

    def _rollback_created(self):
        if self._created_container is None:
            return
        identity, image_id, launch = self._created_container
        self._created_container = None
        try:
            current = self._inspect(identity)
            self._match_image([current], image_id)
            if current.get("launch") != launch:
                raise ControlError("docker_rollback_unverified")
            self._call(["docker", "rm", "--force", identity], "docker_rollback_failed")
        except (ControlError, OSError):
            log.warning("docker_runtime code=docker_rollback_failed")
            raise ControlError("docker_rollback_failed") from None

    def _rollback_started(self):
        """Restore only the exact stopped instance started by this attempt."""
        attempt = getattr(self, "_started_container", None)
        if attempt is None:
            return
        self._started_container = None
        identity, image_id, launch = attempt
        current = self._inspect(identity)
        self._match_image([current], image_id)
        if current.get("launch") != launch:
            raise ControlError("docker_rollback_unverified")
        if current["running"]:
            self._call(
                ["docker", "stop", "--time", "35", identity], "docker_rollback_failed", timeout=45
            )
        current = self._inspect(identity)
        self._match_image([current], image_id)
        if current.get("launch") != launch or current["running"]:
            raise ControlError("docker_rollback_unverified")
        log.info("docker_runtime operation=rollback_started code=ok")

    def _record_created(self, image_id, launch):
        containers = self._containers()
        self._match_image(containers, image_id)
        if containers:
            if launch is None or containers[0].get("launch") != launch:
                raise ControlError("docker_rollback_unverified")
            self._created_container = (containers[0]["id"], image_id, launch)

    def _start_candidate(self, manifest: dict) -> dict:
        self._manifest(allow_missing=True, check_contract=False)
        self._validate_manifest(manifest)
        return self._start_image(manifest["image_id"], open_browser=False, candidate=True)

    def _dispose_stopped_for_repair(self, current) -> None:
        """Explicit repair may remove an owned stopped container, never its image/data."""
        manifest = self._manifest(check_contract=False)
        if manifest is None:
            raise ControlError("docker_manifest_missing")
        containers = self._containers()
        self._match_image(containers, manifest["image_id"])
        for container in containers:
            checked = self._inspect(container["id"])
            if checked["running"] or checked["state"] not in ("created", "exited", "dead"):
                raise ControlError("runtime_stop_current_required")
            if self.store.read() != current:
                raise ControlError("runtime_mode_changed")
            self._call(["docker", "rm", container["id"]], "docker_repair_disposition_failed")
            log.info("docker_runtime operation=repair_disposition code=ok")
        if self._containers():
            raise ControlError("docker_ownership_mismatch")
