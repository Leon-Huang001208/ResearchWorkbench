"""Installation, runtime, doctor diagnostics, log streaming, and Tabbit status mixin."""

from __future__ import annotations

import json
import re
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._facade import _facade

if TYPE_CHECKING:
    from ..service_diagnostics import ServiceProbe


class DiagnosticsMixin:
    """Environment discovery, doctor checks, active-research checks, logs, and Tabbit status."""

    @staticmethod
    def _executable_version(path: str) -> str | None:
        sm = _facade()
        try:
            result = sm.subprocess.run(
                [path, "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode != 0:
                return None
            return (result.stdout or result.stderr).strip()[:80] or None
        except (OSError, sm.subprocess.SubprocessError):
            return None

    def _installed_package_versions(self) -> dict[str, str | None]:
        sm = _facade()
        script = (
            "import importlib.metadata as m, json\n"
            "out = {}\n"
            "for name in ('cjpy', 'requests', 'urllib3'):\n"
            "    try:\n"
            "        out[name] = m.version(name)\n"
            "    except m.PackageNotFoundError:\n"
            "        out[name] = None\n"
            "print(json.dumps(out))\n"
        )
        try:
            result = sm.subprocess.run(
                [self.python, "-c", script],
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
            value = json.loads(result.stdout) if result.returncode == 0 else {}
            return {
                name: str(value[name]) if isinstance(value.get(name), str) else None
                for name in ("cjpy", "requests", "urllib3")
            }
        except (
            OSError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
            sm.subprocess.SubprocessError,
        ):
            return {name: None for name in ("cjpy", "requests", "urllib3")}

    def _node_diagnosis(self) -> tuple[str | None, str | None]:
        """Classify Node with the shared Web installation contract."""
        sm = _facade()
        if not sm.Path(self.node).is_file():
            return None, "node_unavailable"
        version = self._executable_version(self.node)
        return version, sm.node_version_issue(version)

    def _read_install_manifest(self) -> dict[str, Any]:
        path = self.data_root.parent / "install" / "manifest.json"
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024:
                return {}
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) and value.get("schema_version") == 1 else {}
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return {}

    def _read_resident_service_config(self) -> dict[str, Any]:
        sm = _facade()
        path = self.data_root.parent / "resident" / "service.json"
        try:
            info = path.lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > 64 * 1024
            ):
                return {}
            if sm.os.name == "posix" and (
                info.st_uid != sm.os.getuid() or bool(info.st_mode & 0o077)
            ):
                return {}
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) and value.get("schema_version") == 1 else {}
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _real_user_home() -> Path | None:
        sm = _facade()
        if sm.os.name != "posix":
            return None
        try:
            import pwd

            return sm.Path(pwd.getpwuid(sm.os.getuid()).pw_dir)
        except (ImportError, KeyError, OSError):
            return None

    def _resolve_node_executable(self, explicit: str | None) -> str:
        sm = _facade()
        if explicit:
            return explicit
        configured = sm.os.environ.get("RESEARCH_NODE_BINARY")
        if configured:
            return configured
        service_cfg = self._read_resident_service_config()
        cfg_node = service_cfg.get("node")
        if isinstance(cfg_node, str) and cfg_node and sm.Path(cfg_node).is_file():
            return cfg_node
        codex_node = (
            sm.Path.home()
            / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
        )
        if codex_node.is_file() and sm.os.access(codex_node, sm.os.X_OK):
            return str(codex_node)
        which_node = sm.shutil.which("node")
        if which_node:
            which_path = sm.Path(which_node)
            if not which_path.is_file() or not sm.os.access(which_path, sm.os.X_OK):
                return which_node
            version = self._executable_version(which_node)
            if version and sm.node_version_issue(version) is None:
                return which_node
        toolchain = self.data_root.parent / "toolchain"
        if toolchain.is_dir():
            for entry in sorted(toolchain.glob("node-v24.*"), reverse=True):
                cand = entry / ("node.exe" if sm.os.name == "nt" else "bin/node")
                if cand.is_file() and sm.os.access(cand, sm.os.X_OK):
                    ver = self._executable_version(str(cand))
                    if ver and sm.node_version_issue(ver) is None:
                        return str(cand)
        if sm.os.name == "posix":
            try:
                import pwd

                real_home = sm.Path(pwd.getpwuid(sm.os.getuid()).pw_dir)
                for cand_root in (real_home / ".research-workbench/toolchain",):
                    if cand_root.is_dir():
                        for entry in sorted(cand_root.glob("node-v24.*"), reverse=True):
                            cand = entry / "bin/node"
                            if cand.is_file() and sm.os.access(cand, sm.os.X_OK):
                                ver = self._executable_version(str(cand))
                                if ver and sm.node_version_issue(ver) is None:
                                    return str(cand)
                real_codex = (
                    real_home
                    / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
                )
                if real_codex.is_file() and sm.os.access(real_codex, sm.os.X_OK):
                    ver = self._executable_version(str(real_codex))
                    if ver and sm.node_version_issue(ver) is None:
                        return str(real_codex)
            except (ImportError, KeyError, OSError):
                pass
        return which_node or "/usr/local/bin/node"

    def _project_release_revision(self) -> str | None:
        sm = _facade()
        meta_path = self.project_root / ".rwb-release.json"
        try:
            info = meta_path.lstat()
            if (
                not stat.S_ISLNK(info.st_mode)
                and stat.S_ISREG(info.st_mode)
                and info.st_size <= 64 * 1024
            ):
                payload = json.loads(meta_path.read_text(encoding="utf-8"))
                rev = payload.get("revision") if isinstance(payload, dict) else None
                if isinstance(rev, str) and re.fullmatch(r"[a-f0-9]{40}", rev):
                    return rev
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            pass
        try:
            git_binary = sm.shutil.which("git") or "/usr/bin/git"
            out = sm.subprocess.check_output(
                [git_binary, "-C", str(self.project_root), "rev-parse", "HEAD"],
                text=True,
                stderr=sm.subprocess.DEVNULL,
                timeout=5,
            ).strip()
            if re.fullmatch(r"[a-f0-9]{40}", out):
                return out
        except (OSError, sm.subprocess.SubprocessError):
            pass
        return None

    def _is_active_release_checkout(
        self, expected_revision: str, service_cfg: dict[str, Any]
    ) -> bool:
        if not isinstance(expected_revision, str) or not re.fullmatch(
            r"[a-f0-9]{40}", expected_revision
        ):
            return False
        meta_path = self.project_root / ".rwb-release.json"
        if (
            meta_path.is_file()
            and not meta_path.is_symlink()
            and self._project_release_revision() == expected_revision
        ):
            return True
        current_link = self.data_root.parent / "current"
        if current_link.is_symlink():
            try:
                if (
                    current_link.resolve(strict=True) == self.project_root.resolve()
                    and self._project_release_revision() == expected_revision
                ):
                    return True
            except OSError:
                pass
        return bool(service_cfg and self._project_release_revision() == expected_revision)

    @staticmethod
    def _is_transient_startup_probe(payload: dict[str, Any]) -> bool:
        if payload.get("active") is not True:
            return False
        witness = payload.get("activity_witness")
        if not isinstance(witness, dict):
            return False
        checks = witness.get("checks")
        sources = witness.get("sources")
        if not isinstance(checks, dict) or not isinstance(sources, dict):
            return False
        transient_checks = {"sdk_aggregate", "datahub_tasks"}
        has_datahub_task = checks.get("datahub_tasks") is True
        has_sdk_probe = checks.get("sdk_aggregate") is True
        if not (has_datahub_task or has_sdk_probe):
            return False
        for name, val in checks.items():
            if name not in transient_checks and val is not False:
                return False
        public_running = False
        for src_name, row in sources.items():
            if not isinstance(row, dict):
                return False
            if row.get("cleanup_unconfirmed") is not False:
                return False
            running = row.get("running")
            if running is None:
                return False
            if running is True:
                if src_name not in {"baostock", "akshare", "openbb"}:
                    return False
                public_running = True
        return has_datahub_task or public_running

    def _active_research_read_only(self, probe: ServiceProbe) -> list[str]:
        """Built-in DSH runtime has been removed; no built-in runtime sessions exist."""
        del probe
        return []

    def _web_research_active_read_only(self, probe: ServiceProbe) -> bool:
        sm = _facade()
        index_path = self.data_root / "index.json"
        try:
            info = index_path.lstat()
        except FileNotFoundError:
            info = None
        except OSError:
            return True
        if info is not None:
            if (
                stat.S_ISLNK(info.st_mode)
                or not stat.S_ISREG(info.st_mode)
                or info.st_size > 64 * 1024 * 1024
            ):
                return True
            try:
                index = json.loads(index_path.read_text(encoding="utf-8"))
                if not isinstance(index, dict):
                    return True
                if "automation_runs" in index:
                    auto_runs = index["automation_runs"]
                    if not isinstance(auto_runs, dict):
                        return True
                    for row in auto_runs.values():
                        if not isinstance(row, dict):
                            return True
                        if row.get("research_status") in {"queued", "running"}:
                            return True
                if "asset_history_jobs" in index:
                    history_jobs = index["asset_history_jobs"]
                    if not isinstance(history_jobs, dict):
                        return True
                    for row in history_jobs.values():
                        if not isinstance(row, dict):
                            return True
                        if "state" in row and "status" in row and row["state"] != row["status"]:
                            return True
                        state = row.get("state", row.get("status"))
                        if state not in {"completed", "failed", "cancelled", "interrupted"}:
                            return True
            except (
                OSError,
                UnicodeError,
                TypeError,
                ValueError,
                AttributeError,
                json.JSONDecodeError,
            ):
                return True
        if probe.port_state == "listening" and (self.run_root / "web.json").is_file():
            deadline = sm.time.monotonic() + 45.0
            while True:
                try:
                    status = self._json_request(self.web_port, "GET", "/api/research/resident")
                except sm.ServiceManagerError:
                    return True
                if status.get("active") is False:
                    break
                if self._is_transient_startup_probe(status) and sm.time.monotonic() < deadline:
                    sm.time.sleep(0.5)
                    continue
                return True
        return False

    def _installation_diagnosis(self) -> dict[str, Any]:
        """Return installation facts without probing or mutating service health."""
        sm = _facade()
        manifest = self._read_install_manifest()
        lock = self.project_root / "requirements" / "web.lock"
        try:
            lock_sha256 = sm.hashlib.sha256(lock.read_bytes()).hexdigest()
        except OSError:
            lock_sha256 = None
        package_versions = self._installed_package_versions()
        environment_owned = (self.project_root / ".venv" / sm.ENVIRONMENT_MARKER).is_file()
        lock_matches = bool(lock_sha256 and manifest.get("web_lock_sha256") == lock_sha256)
        cjpy_ready = (
            package_versions.get("cjpy") == sm.CJPY_VERSION
            and bool(package_versions.get("requests"))
            and bool(package_versions.get("urllib3"))
            and manifest.get("cjpy_version") == sm.CJPY_VERSION
            and manifest.get("cjpy_sha256") == sm.CJPY_SHA256
        )
        node_version, node_issue = self._node_diagnosis()
        issues = []
        for ready, code in (
            (manifest.get("status") == "installed", "install_manifest_invalid"),
            (environment_owned, "environment_not_owned"),
            (lock_matches, "web_lock_mismatch"),
            (cjpy_ready, "cjpy_not_ready"),
        ):
            if not ready:
                issues.append(code)
        if node_issue is not None:
            issues.append(node_issue)
        return {
            "schema_version": 1,
            "ok": not issues,
            "issues": issues,
            "python": {
                "version": self._executable_version(self.python),
                "environment_owned": environment_owned,
                "lock_sha256": lock_sha256,
                "lock_matches_manifest": lock_matches,
            },
            "node": {"version": node_version},
            "cjpy": {
                "version": package_versions.get("cjpy"),
                "wheel_sha256": sm.CJPY_SHA256 if cjpy_ready else None,
                "requests": package_versions.get("requests"),
                "urllib3": package_versions.get("urllib3"),
                "ready": cjpy_ready,
            },
            "data": {"ready": self.data_root.is_dir()},
        }

    @staticmethod
    def _external_harnesses_diagnostic() -> dict[str, Any]:
        """Non-blocking, path-free external harness CLI detection summary."""
        sm = _facade()
        candidates = (
            ("codex", "codex"),
            ("claude_code", "claude"),
            ("antigravity", "agy"),
            ("external_dsh", "dsh"),
            ("opencode", "opencode"),
            ("openclaw", "openclaw"),
            ("hermes", "hermes"),
        )
        ready_providers: list[str] = []
        try:
            from ..harness_registry.discovery import resolve_executable

            for provider_id, binary in candidates:
                if resolve_executable(binary) is not None:
                    ready_providers.append(provider_id)
        except (ImportError, OSError, RuntimeError, ValueError):
            sm.log.warning("external_harnesses_diagnostic_failed")
        return {
            "status": "ready" if ready_providers else "none_detected",
            "ready_count": len(ready_providers),
            "ready_providers": ready_providers,
            "non_blocking": True,
        }

    def _model_diagnosis(self) -> tuple[bool, tuple[str, ...]]:
        """Read safe model configuration/catalog facts without generation calls."""
        sm = _facade()
        warnings: list[str] = []
        try:
            runtime = self._json_request(self.web_port, "GET", "/api/research/runtime")
        except sm.ServiceManagerError:
            return False, ("model_catalog_unavailable",)
        self._diagnostic_web_access = self._web_access_diagnosis(runtime)
        research_bot = runtime.get("research_bot")
        self._diagnostic_research_bot = sm.research_bot_diagnostic(
            research_bot.get("configuration") if isinstance(research_bot, dict) else None
        )
        provider = runtime.get("provider")
        model = runtime.get("model")
        configured = (
            isinstance(provider, str)
            and bool(provider.strip())
            and isinstance(model, str)
            and bool(model.strip())
        )
        credential_configured = runtime.get("credential_configured") is True
        if not configured:
            warnings.append("model_configuration_missing")
        if not credential_configured:
            warnings.append("model_credential_missing")

        catalog_ready = False
        try:
            catalog = self._json_request(self.web_port, "GET", "/api/research/models")
            groups = catalog.get("groups")
            failures = catalog.get("failures")
            catalog_ready = isinstance(groups, list) and isinstance(failures, list) and not failures
            if not catalog_ready:
                warnings.append("model_catalog_unavailable")
        except sm.ServiceManagerError:
            warnings.append("model_catalog_unavailable")
        stable_warnings = tuple(dict.fromkeys(warnings))
        return configured and credential_configured and catalog_ready, stable_warnings

    def _web_access_diagnosis(self, runtime: dict[str, Any]) -> dict[str, Any]:
        """Project the already-read Host status without extra HTTP requests."""
        access = runtime.get("web_access")
        if isinstance(access, dict):
            if access.get("mode") == "loopback" and access.get("origin") is None:
                return {"mode": "loopback", "origin": None}
            origin = access.get("origin")
            if (
                access.get("mode") == "tailscale"
                and isinstance(origin, str)
                and re.fullmatch(
                    r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.tail[a-z0-9]+\.ts\.net", origin
                )
            ):
                return {"mode": "tailscale", "origin": origin}
        return {"mode": "unknown", "origin": None}

    def doctor(self) -> dict[str, Any]:
        """Return a path-free, credential-free Web installation diagnosis."""
        sm = _facade()
        from research_workbench_entrypoint.resident.admission import diagnostic

        from ..event_diagnostics import event_diagnostic
        from ..knowledge_backend.diagnostics import knowledge_diagnostic
        from ..mcp_runtime.managed_sandbox import POLICY_VERSION, available
        from ..shell_assets import shell_assets_diagnostic
        from ..warehouse_diagnostics import warehouse_diagnostic

        diagnosis = self._installation_diagnosis()
        probes = self._service_probes()
        installation_issues = diagnosis.get("issues", [])
        if not isinstance(installation_issues, list):
            installation_issues = []
        service_issues = [issue for probe in probes for issue in probe.issues]
        installation_ok = bool(diagnosis.get("ok"))
        product_ready = all(probe.ready for probe in probes)
        # A stopped/old Host must not inherit the previous diagnosis's state.
        self._diagnostic_web_access = {"mode": "unknown", "origin": None}
        self._diagnostic_research_bot = sm.research_bot_diagnostic()
        model_ready, model_warnings = self._model_diagnosis() if product_ready else (False, ())
        warnings = list(dict.fromkeys([*model_warnings, *sm.proxy_warnings(sm.os.environ)]))
        office_fact = sm.read_private_json(
            self.data_root / "integrations/status.json",
            trusted_root=self.data_root.parent,
            max_bytes=sm.STATE_LIMIT_BYTES,
        )
        office_value = office_fact.value if office_fact.state == "valid" else {}
        office_owner = sm.hashlib.sha256(
            json.dumps(
                {
                    "coordinator": str((self.data_root / "integrations").resolve()),
                    "manager": str((self.data_root / "local-integrations").resolve()),
                },
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        office_scope_valid = (
            isinstance(office_value, dict) and office_value.get("office_owner") == office_owner
        )
        office_consents = office_value.get("consents", {}) if office_scope_valid else {}
        if not isinstance(office_consents, dict):
            office_consents = {}
        office_auto = {
            "state": "known" if office_scope_valid or office_fact.state == "missing" else "unknown",
            "targets": {
                name: office_consents.get(f"local:{name}_app") is True
                for name in ("excel", "word", "powerpoint")
            },
            "scope": "owned_instance",
            "disable_at": "settings/local",
            "system_prompts": "manual_required",
            "cleanup": "registered_test_documents_only",
        }
        if office_auto["state"] == "unknown":
            sm.log.warning("office_auto_doctor_state_unknown")
        return {
            **diagnosis,
            "runtime_mode": "native",
            "capabilities": sm.platform_capabilities("native"),
            "schema_version": 2,
            "ok": installation_ok,
            "installation_ok": installation_ok,
            "product_ready": product_ready,
            "model_ready": model_ready,
            "web_access": self._diagnostic_web_access,
            "research_bot": self._diagnostic_research_bot,
            "resident": diagnostic(self.data_root.parent),
            "issues": list(dict.fromkeys([*installation_issues, *service_issues])),
            "warnings": warnings,
            "services": {probe.role: probe.public() for probe in probes},
            "office_auto_verification": office_auto,
            "weekly_report": self._weekly_report_diagnostic(),
            "ai_news": self._ai_news_diagnostic(),
            "external_harnesses": (
                self._external_harnesses_diagnostic()
                if hasattr(self, "_external_harnesses_diagnostic")
                else {"status": "not_checked", "ready_count": 0, "ready_providers": []}
            ),
            "shell_frontend": shell_assets_diagnostic(self.project_root / "app/research_web"),
            "research_warehouse": warehouse_diagnostic(self.data_root),
            "event_research": event_diagnostic(self.data_root),
            "knowledge_backend": knowledge_diagnostic(self.data_root),
            "openbb_runtime": sm.openbb_diagnostic(self.data_root),
            "mcp_managed_local_sandbox": {
                "available": available(),
                "policy": POLICY_VERSION,
                "runtime": "python",
                "network": False,
                "child_processes": False,
                "supplier_credentials": False,
                "acceptance": "NOT_RUN",
            },
        }

    def _openbb_diagnostic(self) -> dict[str, Any]:
        """Path-free optional external OpenBB interpreter readiness check."""
        sm = _facade()
        return sm.openbb_diagnostic(self.data_root)

    def _weekly_report_diagnostic(self) -> dict:
        """Dependency discovery only; never start a vendor session or run a report."""
        sm = _facade()
        try:
            from ..datahub.providers_wind_api import WindClientAPIProvider

            readiness = WindClientAPIProvider().readiness()
            return {
                "provider": "wind_client_api",
                "dependency_ready": readiness["dependency_ready"],
                "status": readiness["status"],
                "code": readiness.get("code"),
                "source_contract": "not_checked",
                "live_acceptance": "NOT_RUN",
                "model_acceptance": "NOT_RUN",
            }
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            sm.log.warning("report_weekly_doctor_failed", error_type=type(exc).__name__)
            return {
                "status": "unavailable",
                "code": "weekly_diagnostic_failed",
                "live_acceptance": "NOT_RUN",
                "model_acceptance": "NOT_RUN",
            }

    def _ai_news_diagnostic(self) -> dict:
        """Optional editorial readiness never grants model or collection acceptance."""
        sm = _facade()
        from research_workbench_entrypoint.ai_news_manager import AiNewsManager
        from research_workbench_entrypoint.ai_news_transport import AiNewsError

        try:
            return AiNewsManager(self.project_root, self.data_root).doctor()
        except (AiNewsError, OSError, ValueError, RuntimeError):
            sm.log.warning("ai_news_doctor_failed")
            return {
                "state": "invalid",
                "code": "ai_news_diagnostic_failed",
                "modelAcceptance": "NOT_RUN",
            }

    def _validate_log_ownership(self) -> dict[str, tuple[bytes, tuple[int, ...]]]:
        """Read exact Native state without deleting stale state or probing Docker."""
        sm = _facade()
        from research_workbench_entrypoint.runtime_mode import (
            RuntimeModeError,
            _identity,
            _read_bytes,
        )

        proofs: dict[str, tuple[bytes, tuple[int, ...]]] = {}
        try:
            for process in self._processes():
                try:
                    raw, identity = _read_bytes(self._state_path(process.role))
                except FileNotFoundError:
                    if (self.log_root / f"{process.role}.log").exists():
                        raise sm.ServiceManagerError("native_logs_ownership_unknown")
                    continue
                state = self._probe_state(process)
                if state.state != "valid":
                    raise sm.ServiceManagerError("native_logs_ownership_unknown")
                _, observed = self._probe_pid_and_ownership(process, state)
                if observed.process != "missing" and observed.ownership != "owned":
                    raise sm.ServiceManagerError("native_logs_ownership_unknown")
                # Bind the validated fact chain to the exact bytes and inode read.
                confirmed_raw, confirmed_identity = _read_bytes(self._state_path(process.role))
                if confirmed_raw != raw or _identity(confirmed_identity) != _identity(identity):
                    raise sm.ServiceManagerError("native_logs_ownership_unknown")
                proofs[process.role] = (raw, _identity(identity))
            return proofs
        except (OSError, ValueError, RuntimeModeError):
            sm.log.warning("native_logs_ownership_unknown")
            raise sm.ServiceManagerError("native_logs_ownership_unknown") from None

    def logs(self, *, tail: int = 100, follow: bool = False) -> int:
        """Read only owned runtime.log/web.log, bounded to 64 KiB and 300 seconds."""
        sm = _facade()
        if self._endpoint_error:
            raise sm.ServiceManagerError(self._endpoint_error, code=self._endpoint_error)
        from research_workbench_entrypoint.docker_runtime import MAX_OUTPUT, safe_log_text
        from research_workbench_entrypoint.runtime_mode import (
            RuntimeModeError,
            _identity,
            _pin_posix_parents,
            _pin_windows_parents,
        )

        if type(tail) is not int or not 0 <= tail <= 10000:
            raise sm.ServiceManagerError("native_logs_tail_invalid")
        offsets: dict[str, tuple[int, int, int]] = {}
        pending: dict[str, bytes] = {}
        consumed = 0
        emitted = 0
        deadline = sm.time.monotonic() + 300
        try:
            while True:
                ownership = self._validate_log_ownership()
                output = []
                files = {}
                try:
                    pin = _pin_windows_parents if sm.os.name == "nt" else _pin_posix_parents
                    with (
                        sm.runtime_state_directory(self.log_root),
                        pin(self.log_root / "web.log", node_only=True) as parent,
                    ):
                        for role in ("web",):
                            path = self.log_root / f"{role}.log"
                            name = str(path) if parent is None else path.name
                            try:
                                before = sm.os.stat(name, dir_fd=parent, follow_symlinks=False)
                            except FileNotFoundError:
                                continue
                            if role not in ownership:
                                raise sm.ServiceManagerError("native_logs_ownership_unknown")
                            if (
                                not stat.S_ISREG(before.st_mode)
                                or before.st_nlink != 1
                                or getattr(before, "st_file_attributes", 0) & 0x400
                                or (sm.os.name == "posix" and before.st_uid != sm.os.getuid())
                            ):
                                raise sm.ServiceManagerError("native_logs_unsafe")
                            descriptor = sm.os.open(
                                name,
                                sm.os.O_RDONLY
                                | getattr(sm.os, "O_NOFOLLOW", 0)
                                | getattr(sm.os, "O_NONBLOCK", 0),
                                dir_fd=parent,
                            )
                            with sm.os.fdopen(descriptor, "rb") as stream:
                                identity = sm.os.fstat(stream.fileno())
                                key = (identity.st_dev, identity.st_ino)
                                if _identity(identity) != _identity(before):
                                    raise sm.ServiceManagerError("native_logs_unsafe")
                                previous = offsets.get(role)
                                if previous and (
                                    previous[:2] != key or identity.st_size < previous[2]
                                ):
                                    raise sm.ServiceManagerError("native_logs_changed")
                                start = (
                                    previous[2]
                                    if previous
                                    else max(0, identity.st_size - MAX_OUTPUT // 2)
                                )
                                if not previous and tail == 0:
                                    start = identity.st_size
                                stream.seek(start)
                                chunk = stream.read(min(MAX_OUTPUT // 2, MAX_OUTPUT - consumed))
                                consumed += len(chunk)
                                offsets[role] = (*key, stream.tell())
                                if _identity(sm.os.fstat(stream.fileno())) != _identity(identity):
                                    raise sm.ServiceManagerError("native_logs_changed")
                                files[role] = _identity(identity)
                            if not previous and start and chunk:
                                chunk = chunk.partition(b"\n")[2]
                            chunk = pending.get(role, b"") + chunk
                            if follow:
                                boundary = chunk.rfind(b"\n") + 1
                                pending[role], chunk = chunk[boundary:], chunk[:boundary]
                            lines = safe_log_text(chunk.decode("utf-8", "replace")).splitlines()
                            if not previous:
                                lines = lines[-tail:] if tail else []
                            output.append("\n".join(lines) + ("\n" if lines else ""))
                        if self._validate_log_ownership() != ownership:
                            raise sm.ServiceManagerError("native_logs_ownership_unknown")
                        for role, identity in files.items():
                            path = self.log_root / f"{role}.log"
                            name = str(path) if parent is None else path.name
                            try:
                                current = sm.os.stat(name, dir_fd=parent, follow_symlinks=False)
                            except FileNotFoundError:
                                raise sm.ServiceManagerError("native_logs_changed") from None
                            if _identity(current) != identity:
                                raise sm.ServiceManagerError("native_logs_changed")
                except FileNotFoundError:
                    if files or output:
                        raise sm.ServiceManagerError("native_logs_changed") from None
                for text in output:
                    encoded = text.encode("utf-8")[: MAX_OUTPUT - emitted]
                    emitted += len(encoded)
                    sys.stdout.write(encoded.decode("utf-8", "ignore"))
                sys.stdout.flush()
                if not follow:
                    return 0
                if (
                    consumed >= MAX_OUTPUT
                    or emitted >= MAX_OUTPUT
                    or sm.time.monotonic() >= deadline
                ):
                    raise sm.ServiceManagerError("native_logs_limit")
                sm.time.sleep(0.1)
        except (OSError, sm.RuntimeStateError, RuntimeModeError):
            sm.log.warning("native_logs_unsafe")
            raise sm.ServiceManagerError("native_logs_unsafe") from None

    def tabbit_status(self) -> dict[str, Any]:
        """Return the safe, read-only Tabbit diagnostic exposed by the BFF."""
        sm = _facade()
        if not self._web_healthy():
            raise sm.ServiceManagerError("Research Web 尚未就绪；请先运行 rwb web start")
        value = self._json_request(self.web_port, "GET", "/api/research/runtime/tabbit")
        allowed = {
            "status",
            "browser_enabled",
            "web_fetch_enabled",
            "plugin_version",
            "browser_version",
            "launcher_present",
            "cli_available",
            "online_instances",
            "selected_instance",
            "restart_required",
        }
        return {key: value.get(key) for key in allowed}
