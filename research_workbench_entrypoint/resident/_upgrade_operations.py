"""Core resident upgrade Operations implementation and transaction executor."""

from __future__ import annotations

import sys

from ._upgrade_trial import _TrialOperationsMixin


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def execute(ops, state, *, recovering=False):
    """Keep every signal/install behind durable intent; uncertain drains stay fenced."""
    _m = _facade()
    if recovering and state.get("mode") in _m.TRIAL_MODES:
        try:
            terminal = ops.recover_trial_terminal(state)
            if terminal is not None:
                return terminal
        except Exception:
            _m.log.exception("trial_retirement_terminal_recovery_pending")
            return {"status": "recovery_required"}
    if not recovering:
        try:
            idle = ops.idle()
        except (_m.MaintenanceBusy, _m.UpdateBlocked, OSError, ValueError):
            _m.log.warning("model_upgrade_activity_unknown")
            idle = False
        if idle is not True:
            return {"status": "deferred"}
        try:
            ops.checkpoint(state, "prepared")
            for action in _m.FORWARD:
                ops.checkpoint(state, action)
                ops.action(action, state)
        except _m.MaintenanceBusy:
            _m.log.warning("model_upgrade_drain_deferred")
            return {"status": "recovery_required"}
        except Exception:
            _m.log.exception("model_upgrade_candidate_failed")
        else:
            # A finish failure can occur AFTER HTTP admission has reopened.
            # Never signal/reinstall from this stack after that boundary. A new
            # recovery invocation must first reacquire and validate all fences.
            try:
                return ops.finish(state, "deployed")
            except Exception:
                _m.log.exception("model_upgrade_completion_unknown")
                return {"status": "completion_unknown"}
    try:
        if ops.idle() is not True:
            return {"status": "recovery_required"}
        for action in _m.BACKWARD:
            ops.checkpoint(state, action)
            ops.action(action, state)
        return ops.finish(state, "rolled_back")
    except Exception:
        _m.log.exception("model_upgrade_recovery_pending")
        return {"status": "recovery_required"}


class Operations(_TrialOperationsMixin):
    def __init__(self, home, state, manager, lease, fence):
        _m = _facade()
        self.home, self.state, self.manager, self.lease, self.fence = (
            home,
            state,
            manager,
            lease,
            fence,
        )
        self.root, self.server = home / "resident", home / "server"
        self._trial_owned_birth_journal = (
            _m.copy.deepcopy(_m.read_json(fence.journal))
            if state.get("mode") in _m.TRIAL_MODES
            and isinstance(fence, _m.BirthFence)
            and fence.owns_journal
            else None
        )
        self._trial_terminal_resume = False

    def prepare_fence(self, state):
        """Publish recoverable ownership before any reservation side effects."""
        _m = _facade()
        if state.get("mode") in _m.EVENT_PRESERVATION_MODES:
            _m.verify_event_schedules(self.home, state)
        state["before"] = _m.g.preservation(self.home)
        if state.get("mode") in _m.BUSINESS_INDEX_MODES or state.get("mode") in _m.TRIAL_MODES:
            state["asset_index_before"] = _m.asset_index_snapshot(self.home)
        if state.get("mode") in _m.ATTACHED_MCP_PRESERVATION_MODES:
            self.research_bot_gateway_health(
                previous=not _m.post_deploy_rollback(state), fenced=False
            )
        state["phase"] = "preparing"
        _m.verify_serve(state["config"]["private_origin"], state.get("mode"))
        _m.g.write_upgrade_journal(self.server / "run/gateway-upgrade.json", state)
        _m.verify_private_fence(state["config"]["private_origin"])

    def idle(self):
        """A proved stopped role is safe; any live/unknown native or Host work is not."""
        _m = _facade()
        if self.state.get("mode") in _m.EVENT_PRESERVATION_MODES:
            _m.verify_event_schedules(self.home, self.state)
        if self.state.get("mode") in _m.TRIAL_MODES:
            self.check_trial_processes()
            return True  # Authorization to abort; never an assertion of idle.
        if self.state.get("mode") in {
            _m.DISCOVERY_MODE,
            _m.FINGPT_MODE,
            _m.REVIEWED_MODE,
            _m.ASSET_V8_MODE,
            _m.ASSET_V9_MODE,
            _m.MARKET_PREVIEW_MODE,
            _m.MARKET_BREADTH_MODE,
            _m.EVENT_MODE,
            _m.MARKET_LIVE_MODE,
            _m.MARKET_LIVE_V2_MODE,
            _m.MARKET_DAILY_MODE,
            *_m.ATTACHED_MCP_PRESERVATION_MODES,
            _m.UNIFIED_NAVIGATION_MODE,
            _m.ETF_HISTORICAL_MODE,
            _m.ETF_WEEKLY_ADMISSION_MODE,
            _m.ETF_WEEKLY_ADMISSION_V2_MODE,
        } and not _m.discovery_background_idle(self.home):
            _m.log.warning("discovery_deploy_background_not_quiet")
            return False
        _m.g.no_private_processes(self.server)
        if not _m.reserved_owners(self.server, self.state["transaction"]):
            return False
        probes = list(self.manager._service_probes())
        runtime = next(p for p in probes if p.role == "runtime")
        running = self.manager.status()["services"]
        if any(
            type(running[role][key]) is not bool
            for role in ("web", "runtime")
            for key in ("running", "healthy")
        ):
            return False
        if running["runtime"]["running"]:
            if not running["runtime"]["healthy"]:
                return False
            native = self.manager._active_research_read_only(runtime)
            if native or (
                self.state.get("mode")
                in {
                    *_m.EVENT_PRESERVATION_MODES,
                    *_m.ATTACHED_MCP_PRESERVATION_MODES,
                    _m.FINGPT_MODE,
                    _m.REVIEWED_MODE,
                }
                and type(native) is not list
            ):
                return False
        elif running["web"]["running"]:
            return False
        else:
            # No Host response is not an idle response. Only a journal already
            # fencing primary admission proves our own stopped role boundary.
            if not (self.root / "transaction.json").exists():
                return False
            if not _m.ports_are_free(
                (self.state["config"]["web_port"], self.state["config"]["runtime_port"])
            ):
                return False
        if running["web"]["running"]:
            data = _m.request_json(
                f"http://127.0.0.1:{self.state['config']['web_port']}/api/research/resident"
            )
            if (
                data.get("enabled") is not True
                or data.get("active") is not False
                or data.get("revision")
                not in (
                    _m.previous_for(self.state.get("mode", _m.MODE), self.state.get("previous")),
                    self.state["target"],
                )
            ):
                return False
        if running["web"]["running"] and self.state.get("mode") in {
            _m.MARKET_GAPS_MODE,
            _m.MARKET_HISTORY_MODE,
            _m.MARKET_TERMINAL_MODE,
            _m.MARKET_PREVIEW_MODE,
            _m.MARKET_BREADTH_MODE,
            _m.EVENT_MODE,
            _m.MARKET_LIVE_MODE,
            _m.MARKET_LIVE_V2_MODE,
            _m.MARKET_DAILY_MODE,
            *_m.ATTACHED_MCP_PRESERVATION_MODES,
            _m.UNIFIED_NAVIGATION_MODE,
            _m.REVIEWED_MODE,
            _m.ASSET_V7_MODE,
            _m.ASSET_V8_MODE,
            _m.ASSET_V9_MODE,
            _m.ETF_WEEKLY_MODE,
            _m.DOSSIERS_MODE,
            _m.DISCOVERY_MODE,
            _m.ETF_WEEKLY_V2_MODE,
            _m.ETF_HISTORICAL_MODE,
            _m.ETF_WEEKLY_ADMISSION_MODE,
            _m.ETF_WEEKLY_ADMISSION_V2_MODE,
        }:
            market = _m.request_json(
                f"http://127.0.0.1:{self.state['config']['web_port']}/api/research/market"
            )
            if (
                not isinstance(market, dict)
                or not isinstance(market.get("inflight"), list)
                or market["inflight"]
            ):
                _m.log.info("market_upgrade_collectors_active_or_unknown")
                return False
        index = _m.read_business_index(self.home / "research-web/index.json")
        if self.state.get("mode") in _m.BUSINESS_INDEX_MODES and not _m.asset_queries_idle(index):
            _m.log.info("asset_upgrade_queries_active_or_unknown")
            return False
        rows = index.get("automation_runs")
        return isinstance(rows, dict) and all(
            isinstance(v, dict) and v.get("research_status") not in ("queued", "running")
            for v in rows.values()
        )

    def checkpoint(self, state, phase):
        _m = _facade()
        snapshot_key = (
            "local_knowledge_rollback_snapshot_frozen"
            if state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE
            else "fingpt_rollback_snapshot_frozen"
        )
        if (
            _m.post_deploy_rollback(state)
            and phase == "restore_sources_and_wheel"
            and not state.get(snapshot_key)
        ):
            # Both entrypoints have now drained and stopped. Include any writes
            # made by requests that entered before the maintenance fence.
            _m.verify_fingpt_rollback_retention(self.home)
            state["before"] = _m.g.preservation(self.home)
            state["asset_index_before"] = _m.asset_index_snapshot(self.home)
            state[snapshot_key] = True
        state["phase"] = phase
        _m.verify_serve(state["config"]["private_origin"], state.get("mode"))
        # The old controller may recover only the known previous primary. Its
        # private '/' health cannot pass or remove the root journal under this gate.
        _m.g.write_upgrade_journal(self.server / "run/gateway-upgrade.json", state)
        self.fence.retain = True
        if phase == "prepared" or (
            not (self.root / "transaction.json").exists() and _m.g.job_pid() is not None
        ):
            _m.verify_private_fence(state["config"]["private_origin"])
        _m.c.atomic(self.root / "transaction.json", _m.primary_fence_record(state))
        _m.log.info("model_upgrade_checkpoint", extra={"phase": phase})

    def stop_gateway(self):
        _m = _facade()
        self.require_confirmed_successor_spawn()
        if (
            self.state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
            and self.state.get("successor", {}).get("origin") == "fresh_apply"
        ):
            from . import trial_successor as successor

            successor.stop_fresh_gateway(self)
            return
        if (
            self.state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
            and self.state.get("successor", {}).get("observe_only") is True
        ):
            from . import trial_successor as successor

            successor.observe_stopped(self)
            return
        if self.state.get("mode") in _m.TRIAL_MODES:
            self.stop_trial_gateway()
            return
        if _m.c.digest(_m.Path(self.state["gateway_plist"])) != self.state["gateway_plist_sha256"]:
            raise _m.UpdateBlocked("model_upgrade_job_changed")
        loaded = _m.g.job_state()
        current = _m.g.job_pid()
        if current is None:
            if _m.g.listener_pids():
                raise _m.MaintenanceBusy("model_upgrade_listener_unknown")
            if loaded is None:
                return
        if loaded is None or not self.loaded_job_matches(loaded):
            raise _m.MaintenanceBusy("model_upgrade_process_unknown")
        _m.g.no_private_processes(self.server)
        if current is not None:
            signature = _m.g.process(current)
            if (
                signature is None
                or signature.split(maxsplit=5)[-1] != self.state["gateway_command"]
                or _m.g.listener_pids() != {current}
                or _m.g.native_image(current) != _m.g.native_image(_m.os.getpid())
            ):
                raise _m.MaintenanceBusy("model_upgrade_process_unknown")
            _m.g.no_children(current)
            _m.g.graceful_drain(current, signature, self.state["gateway_command"])
        _m.g.bootout_after_drain(_m.Path(self.state["gateway_plist"]))
        deadline = _m.time.monotonic() + 15
        while _m.g.job_state() is not None or _m.g.listener_pids():
            if _m.time.monotonic() >= deadline:
                raise _m.MaintenanceBusy("model_upgrade_gateway_not_retired")
            _m.time.sleep(0.1)

    def loaded_job_matches(self, raw):
        _m = _facade()
        fields = dict(
            _m.re.findall(r"^\s*(path|program|working directory) = (.+)$", raw, _m.re.MULTILINE)
        )
        payload = _m.plistlib.loads(_m.Path(self.state["gateway_plist"]).read_bytes())
        return (
            fields.get("path") == self.state["gateway_plist"]
            and fields.get("program") == payload["ProgramArguments"][0]
            and fields.get("working directory") == self.state["gateway_project"]
        )

    def install(self, previous):
        _m = _facade()
        sha = (
            _m.previous_for(self.state.get("mode", _m.MODE), self.state.get("previous"))
            if previous
            else self.state["target"]
        )
        for role in ("primary", "gateway"):
            p = _m.Path(self.state[role + "_project"])
            _m.verify_release_repository(self.state, role)
            actual = _m.c.git(p, "rev-parse", "HEAD")
            if actual not in (
                _m.previous_for(self.state.get("mode", _m.MODE), self.state.get("previous")),
                self.state["target"],
            ):
                raise _m.UpdateBlocked("model_upgrade_revision_unknown")
            _m.c.clean(p, actual)
            if self.state.get("mode") in {
                _m.MARKET_LIVE_V2_MODE,
                _m.MARKET_DAILY_MODE,
                *_m.ATTACHED_MCP_PRESERVATION_MODES,
                _m.FINGPT_MODE,
            }:
                started = _m.time.monotonic()
                _m.log.info(
                    "market_live_git_switch_started role=%s restoring=%s timeout_s=%d",
                    role,
                    previous,
                    _m.MARKET_LIVE_V2_GIT_SWITCH_TIMEOUT,
                )
                try:
                    _m.c.run(
                        [
                            "/usr/bin/git",
                            "-c",
                            "gc.auto=0",
                            "-c",
                            "maintenance.auto=false",
                            "switch",
                            "--detach",
                            sha,
                        ],
                        cwd=p,
                        timeout=_m.MARKET_LIVE_V2_GIT_SWITCH_TIMEOUT,
                    )
                    _m.c.clean(p, sha)
                except _m.UpdateBlocked as exc:
                    _m.log.error(
                        "market_live_git_switch_failed role=%s restoring=%s elapsed_ms=%d code=%s",
                        role,
                        previous,
                        int((_m.time.monotonic() - started) * 1000),
                        str(exc),
                    )
                    raise
                _m.log.info(
                    "market_live_git_switch_completed role=%s restoring=%s elapsed_ms=%d",
                    role,
                    previous,
                    int((_m.time.monotonic() - started) * 1000),
                )
            else:
                _m.c.git(p, "switch", "--detach", sha)
        wheel = self.state["old_wheel" if previous else "new_wheel"]
        _m.c.run(
            [
                str(_m.Path(self.state["primary_project"]) / ".venv/bin/python"),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                "--force-reinstall",
                wheel["path"],
            ],
            timeout=180,
        )
        _m.c.atomic(
            self.home / "install/manifest.json",
            (
                {**self.state["manifest"], "code_commit": sha}
                if previous
                else _m.target_manifest(self.state)
            ),
        )

    def start_primary(self, previous):
        _m = _facade()
        if previous and _m.post_deploy_rollback(self.state):
            _m.verify_fingpt_rollback_retention(self.home)
        if self.state.get("mode") in _m.TRIAL_MODES:
            from . import trial_retirement as trial

            trial.validate_retired(
                self.home, self.state["trial_retirement"], transaction=self.state["transaction"]
            )
        _m.os.environ["RESEARCH_RESIDENT_REVISION"] = (
            _m.previous_for(self.state.get("mode", _m.MODE), self.state.get("previous"))
            if previous
            else self.state["target"]
        )
        ports = self.state["config"]["web_port"], self.state["config"]["runtime_port"]
        self.begin_successor_spawn(("web", "runtime"), previous=previous)
        with _m.c.fixed_ports(self.manager, ports):
            self.manager._start_installed(self.lease, open_browser=False)
        if self.state.get("mode") in _m.TRIAL_MODES:
            if self.state.get("mode") == _m.TRIAL_SUCCESSOR_MODE:
                self.state["successor"]["observe_only"] = False
            # Capture publishes the new identities and observation disposition
            # together, without a durable flag/PID disagreement window.
            self.capture_trial_processes(("web", "runtime"))

    def start_gateway(self, previous):
        _m = _facade()
        from app.research_web.multiuser.resident_binding import LegacyBinding

        config = dict(_m.gateway_configuration(self.state, previous))
        if not previous:
            binding = LegacyBinding.discover(self.home, config["binding"]["primary_user_id"])
            if binding.verify().get("revision") != self.state["target"]:
                raise _m.UpdateBlocked("model_upgrade_binding_unverified")
            config.update(
                revision=self.state["target"],
                binding=_m.json.loads(_m.json.dumps(binding.public_config())),
            )
            if self.state.get("mode") in _m.EVENT_PRESERVATION_MODES:
                config["mcp_readonly_enabled"] = False
            if self.state.get("mode") == _m.FINGPT_MODE:
                config["alphadesk_qa"] = True
            if self.state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE:
                config["weknora_origin"] = _m.LOCAL_KNOWLEDGE_ORIGIN
        if not _m.gateway_configuration_matches(self.state, config, previous):
            raise _m.UpdateBlocked("model_upgrade_binding_changed")
        _m.c.atomic(self.server / "resident.json", config)
        if self.state.get("mode") in _m.TRIAL_MODES:
            from . import trial_retirement as trial

            trial.validate_retired(
                self.home, self.state["trial_retirement"], transaction=self.state["transaction"]
            )
        self.begin_successor_spawn(("gateway",), previous=previous)
        self.fence.release_database()
        _m.BirthFence.recover(self.server, expected=self.state["transaction"])
        _m.g.bootstrap(_m.Path(self.state["gateway_plist"]))
        _m.g.wait_health(config, fenced=True)
        if self.state.get("mode") in _m.TRIAL_MODES:
            self.capture_trial_processes(("gateway",))

    def event_gateway_identity(self):
        """Bind the health observation to the original launchd/source/PID identity."""
        _m = _facade()
        if _m.c.digest(_m.Path(self.state["gateway_plist"])) != self.state["gateway_plist_sha256"]:
            raise _m.UpdateBlocked("model_upgrade_job_changed")
        project = _m.Path(self.state["gateway_project"])
        info = project.lstat()
        if project.is_symlink() or [info.st_dev, info.st_ino] != self.state["gateway_identity"]:
            raise _m.UpdateBlocked("model_upgrade_project_changed")
        _m.verify_release_repository(self.state, "gateway")
        loaded, pid = _m.g.job_state(), _m.g.job_pid()
        signature = _m.g.process(pid) if type(pid) is int and pid > 0 else None
        if (
            loaded is None
            or not self.loaded_job_matches(loaded)
            or signature is None
            or signature.split(maxsplit=5)[-1] != self.state["gateway_command"]
            or _m.g.listener_pids() != {pid}
            or _m.g.native_image(pid) != _m.g.native_image(_m.os.getpid())
        ):
            raise _m.UpdateBlocked("event_upgrade_gateway_identity_unknown")
        _m.g.no_children(pid)
        return pid, signature

    def research_bot_gateway_health(self, *, previous, fenced):
        """Certify actual MCP parity with the same gateway process on both entrances."""
        _m = _facade()
        _m.validate_configuration(self.home, self.state)
        path = self.server / "resident.json"
        config = _m.read_json(path)
        if not _m.gateway_configuration_matches(self.state, config, previous):
            raise _m.UpdateBlocked("model_upgrade_gateway_configuration_changed")
        identity = self.event_gateway_identity()
        local = _m.read_event_gateway_health(config)
        remote = _m.request_json(self.state["config"]["private_origin"] + "/api/server/health")
        observed = local.get("mcp_readonly_enabled")
        expected = self.state.get(
            "research_bot_mcp_before", config.get("mcp_readonly_enabled", observed)
        )
        for value in (local, remote):
            if (
                not isinstance(value, dict)
                or value.get("status") != "ready"
                or value.get("revision") != config["revision"]
                or value.get("deployment_fenced") is not fenced
                or value.get("primary_last_verified") is not True
                or value.get("execution_mode", "embedded") != "embedded"
                or type(observed) is not bool
                or value.get("mcp_readonly_enabled") is not expected
            ):
                raise _m.UpdateBlocked("research_bot_upgrade_mcp_runtime_unverified")
        if (
            not _m.gateway_configuration_matches(self.state, _m.read_json(path), previous)
            or self.event_gateway_identity() != identity
        ):
            raise _m.UpdateBlocked("research_bot_upgrade_gateway_observation_changed")
        _m.log.info(
            "research_bot_upgrade_gateway_verified revision=%s mcp=%s", config["revision"], observed
        )
        return observed

    def verify(self, previous):
        _m = _facade()
        sha = (
            _m.previous_for(self.state.get("mode", _m.MODE), self.state.get("previous"))
            if previous
            else self.state["target"]
        )
        if self.state.get("mode") in _m.TRIAL_MODES:
            _m.trial_primary_identity(self.home, sha, self.state)
        else:
            _m.verify_primary(self.home, sha, self.state.get("mode", _m.MODE))
        gateway = _m.read_json(self.server / "resident.json")
        if self.state.get("mode") in {
            *_m.EVENT_PRESERVATION_MODES,
            _m.FINGPT_MODE,
            _m.REVIEWED_MODE,
        }:
            _m.validate_configuration(self.home, self.state)
            if not _m.gateway_configuration_matches(self.state, gateway, previous):
                raise _m.UpdateBlocked("model_upgrade_gateway_configuration_changed")
            gateway_identity = self.event_gateway_identity()
        if self.state.get("mode") in _m.ATTACHED_MCP_PRESERVATION_MODES:
            self.research_bot_gateway_health(previous=previous, fenced=True)
        else:
            _m.g.health(gateway, fenced=True)
            remote = _m.request_json(self.state["config"]["private_origin"] + "/api/server/health")
            if remote.get("revision") != sha or remote.get("deployment_fenced") is not True:
                raise _m.UpdateBlocked("model_upgrade_private_health_failed")
        if self.state.get("mode") in {_m.LOCAL_KNOWLEDGE_MODE, _m.REVIEWED_MODE}:
            primary = _m.request_json(
                f"http://127.0.0.1:{self.state['config']['web_port']}/api/research/resident"
            )
            local = _m.read_event_gateway_health(gateway)
            remote = _m.request_json(self.state["config"]["private_origin"] + "/api/server/health")
            for observed, old in zip(
                (primary, local, remote),
                (
                    self.state["manifest"],
                    self.state["gateway_config"],
                    self.state["gateway_config"],
                ),
            ):
                if observed.get("revision") != sha or observed.get(
                    "alphadesk_qa", False
                ) is not old.get("alphadesk_qa", False):
                    _m.log.warning("local_knowledge_upgrade_execution_mode_changed")
                    raise _m.UpdateBlocked("local_knowledge_upgrade_execution_mode_changed")
            if self.state.get("mode") == _m.REVIEWED_MODE and (
                any(
                    value.get("mcp_readonly_enabled", False)
                    is not self.state["gateway_config"].get("mcp_readonly_enabled", False)
                    for value in (local, remote)
                )
                or not _m.gateway_configuration_matches(
                    self.state, _m.read_json(self.server / "resident.json"), previous
                )
                or self.event_gateway_identity() != gateway_identity
            ):
                raise _m.UpdateBlocked("reviewed_upgrade_gateway_mode_changed")
        if self.state.get("mode") == _m.FINGPT_MODE:
            primary = _m.request_json(
                f"http://127.0.0.1:{self.state['config']['web_port']}/api/research/resident"
            )
            local = _m.read_event_gateway_health(gateway)
            expected = not previous
            for observed in (primary, local, remote):
                actual = (
                    observed.get("alphadesk_qa", False)
                    if previous
                    else observed.get("alphadesk_qa")
                )
                if observed.get("revision") != sha or actual is not expected:
                    raise _m.UpdateBlocked("fingpt_runtime_mode_unverified")
            if (
                not _m.gateway_configuration_matches(
                    self.state, _m.read_json(self.server / "resident.json"), previous
                )
                or self.event_gateway_identity() != gateway_identity
                or any(
                    value.get("mcp_readonly_enabled")
                    is not self.state["gateway_config"].get("mcp_readonly_enabled", False)
                    for value in (local, remote)
                )
            ):
                raise _m.UpdateBlocked("fingpt_gateway_configuration_changed")
        if self.state.get("mode") in _m.EVENT_PRESERVATION_MODES:
            certify_mcp_off = (
                not previous or self.state.get("mode") in _m.MCP_DISABLED_ROLLBACK_MODES
            )
            if certify_mcp_off:
                local = _m.read_event_gateway_health(gateway)
                for value in (local, remote):
                    if (
                        not isinstance(value, dict)
                        or value.get("status") != "ready"
                        or value.get("revision") != sha
                        or value.get("deployment_fenced") is not True
                        or value.get("primary_last_verified") is not True
                        or value.get("mcp_readonly_enabled") is not False
                    ):
                        raise _m.UpdateBlocked("event_upgrade_mcp_runtime_not_disabled")
            if (
                not _m.gateway_configuration_matches(
                    self.state, _m.read_json(self.server / "resident.json"), previous
                )
                or self.event_gateway_identity() != gateway_identity
            ):
                raise _m.UpdateBlocked("event_upgrade_gateway_observation_changed")
            _m.log.info(
                "event_upgrade_gateway_verified revision=%s mcp_off_certified=%s",
                sha,
                certify_mcp_off,
            )
        if self.state.get("mode") in _m.ATTACHED_MCP_PRESERVATION_MODES and not previous:
            bots = _m.request_json(
                f"http://127.0.0.1:{self.state['config']['web_port']}/api/research/research-bots"
            )
            if (
                not isinstance(bots, dict)
                or not isinstance(bots.get("items"), list)
                or not isinstance(bots.get("latest_runs"), list)
            ):
                raise _m.UpdateBlocked("research_bot_upgrade_entry_unverified")
        self.verify_preservation(previous)
        _m.verify_asset_index(self.home, self.state)
        if self.state.get("mode") in _m.EVENT_PRESERVATION_MODES:
            _m.verify_event_schedules(self.home, self.state)
        if _m.model_metadata(self.state["config"]) != self.state["model_before"]:
            raise _m.UpdateBlocked("model_upgrade_credential_metadata_changed")
        if not previous:
            profiles = _m.request_json(
                f"http://127.0.0.1:{self.state['config']['web_port']}/api/research/model-profiles"
            )
            active = [v for v in profiles.get("items", []) if v.get("active") is True]
            if (
                len(active) != 1
                or active[0].get("provider") != self.state["model_before"]["provider"]
                or active[0].get("model") != self.state["model_before"]["model"]
                or active[0].get("credential_configured")
                != self.state["model_before"]["credential_configured"]
            ):
                raise _m.UpdateBlocked("model_upgrade_profile_projection_failed")

    def action(self, name, state):
        _m = _facade()
        if name in ("stop_gateway", "rollback_gateway"):
            self.stop_gateway()
        elif name in ("stop_primary", "rollback_primary"):
            if self.idle() is not True:
                raise _m.MaintenanceBusy("research_active_or_unknown")
            if state.get("mode") in _m.TRIAL_MODES:
                self.stop_trial_primary()
            else:
                self.manager._stop_locked()
        elif name in ("activate_sources_and_wheel", "restore_sources_and_wheel"):
            if (
                name == "activate_sources_and_wheel"
                and state.get("discard_fingpt_history")
                and not state.get("fingpt_history_retired")
            ):
                # Both entrypoints have stopped at this point. Delete chats
                # before installing or creating a rollback baseline; no chat
                # archive is made and code rollback preserves the deletion.
                from app.research_web.fingpt_retirement import retire_fingpt_history
                from app.research_web.store import Store

                roots = [self.home / "research-web"] + [
                    p / "research-web"
                    for p in (self.server / "users").iterdir()
                    if (p / "research-web/index.json").is_file()
                ]
                protected = _m.asset_index_snapshot(self.home)
                retired = [retire_fingpt_history(Store(root)) for root in roots]
                after = _m.asset_index_snapshot(self.home)
                mutable = {"sessions", "receipts", "operation_audit"}
                strip = lambda values: {
                    scope: (
                        {k: v for k, v in record.items() if k not in mutable}
                        if scope == "primary"
                        else {
                            uid: {k: v for k, v in row.items() if k not in mutable}
                            for uid, row in record.items()
                        }
                    )
                    for scope, record in values.items()
                }
                if strip(protected) != strip(after):
                    raise _m.UpdateBlocked("fingpt_retirement_business_data_changed")
                state["fingpt_history_retired"] = retired
                state["before"] = _m.g.preservation(self.home)
                state["asset_index_before"] = after
                self.checkpoint(state, name)
            if state.get("mode") in _m.TRIAL_MODES:
                from . import trial_retirement as trial

                # Code rollback retains the user's committed discard intent.
                # Manual original-byte data restore is a separate offline action.
                if "trial_retirement" not in state:
                    trial.prepare(
                        self,
                        state["trial_authorization"],
                        state["trial_authorization_sha256"],
                        _m.Path(state["trial_backup_parent"]),
                        **self.trial_archive_options(),
                    )
                trial.apply(self)
                trial.validate_retired(
                    self.home, state["trial_retirement"], transaction=state["transaction"]
                )
            self.install(name.startswith("restore"))
            if state.get("mode") in _m.TRIAL_MODES:
                _m.c.atomic(
                    self.root / "config.json",
                    (
                        state["config"]
                        if name.startswith("restore")
                        else _m.validate_trial_rebind(state)
                    ),
                )
        elif name in ("start_primary", "start_previous_primary"):
            self.start_primary("previous" in name)
        elif name in ("start_gateway", "start_previous_gateway"):
            self.start_gateway("previous" in name)
        elif name in ("verify_target", "verify_previous"):
            deadline = _m.time.monotonic() + 30
            while True:
                try:
                    self.verify(name.endswith("previous"))
                    break
                except _m.MaintenanceBusy:
                    remaining = deadline - _m.time.monotonic()
                    if self.state.get("mode") != _m.REVIEWED_MODE or remaining <= 0:
                        raise
                    _m.log.info("reviewed_upgrade_waiting_for_started_host_idle action=%s", name)
                    _m.time.sleep(min(0.5, remaining))
                    if _m.time.monotonic() >= deadline:
                        raise
        else:
            raise _m.UpdateBlocked("model_upgrade_action_unknown")

    def finish(self, state, result):
        _m = _facade()
        _m.validate_configuration(self.home, state)
        _m.verify_asset_index(self.home, state)
        if result == "deployed":
            candidate = {
                k: state[k]
                for k in ("previous", "target", "new_wheel", "old_wheel", "manifest", "proof")
            }
            candidate["compatibility_review"] = {
                "profile": state.get("mode", _m.MODE),
                "blobs": state["reviewed"],
            }
            if "baseline_drift" in state:
                candidate["compatibility_review"]["reconciled_baseline"] = state["baseline_drift"]
            if state.get("mode") == _m.FINGPT_MODE:
                capsule = _m.fingpt_rollback_capsule(self.home, state["target"])
                # Account and model witnesses belong to each maintenance window.
                saved = {
                    key: value
                    for key, value in state.items()
                    if key not in {"before", "asset_index_before", "model_before"}
                }
                _m.g.write_upgrade_journal(capsule, saved)
                candidate["fingpt_rollback_sha256"] = _m.c.digest(capsule)
            if state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE:
                capsule = _m.local_knowledge_rollback_capsule(self.home, state["target"])
                saved = {
                    key: value
                    for key, value in state.items()
                    if key not in {"before", "asset_index_before", "model_before"}
                }
                _m.g.write_upgrade_journal(capsule, saved)
                candidate["local_knowledge_rollback_sha256"] = _m.c.digest(capsule)
            _m.c.atomic(self.root / "accepted.json", candidate)
            _m.c.atomic(self.root / "candidate.json", candidate)
            _m.c.atomic(
                self.root / "baseline-reviews" / (state["target"] + ".json"),
                candidate["compatibility_review"],
            )
            next_config = (
                _m.validate_trial_rebind(state)
                if state.get("mode") in _m.TRIAL_MODES
                else state["config"]
            )
            _m.c.atomic(self.root / "config.json", {**next_config, "baseline": state["target"]})
        else:
            _m.c.atomic(self.root / "config.json", state["config"])
            _m.c.atomic(self.root / "accepted.json", state["accepted"])
            _m.c.atomic(self.root / "candidate.json", state["candidate_before"])
            # An explicit, completed rollback of an accepted FinGPT target is
            # a rehearsal, not a failed apply; preserve any existing quarantine.
            if not (
                result == "rolled_back"
                and state.get("mode") == _m.FINGPT_MODE
                and state.get("fingpt_post_deploy_rollback") is True
            ):
                _m.c.atomic(self.root / "quarantine.json", {"sha": state["target"]})
        record = {
            "status": result,
            "target": state["target"],
            "revision": (
                state["target"]
                if result == "deployed"
                else _m.previous_for(state.get("mode", _m.MODE), state.get("previous"))
            ),
            "preserved": state.get("mode") not in _m.TRIAL_MODES,
            **(
                {
                    "manual_reconciliation_limit": "crash_after_spawn_before_durable_pid",
                    "preservation": "accounts_models_non_session_data",
                    "trial_outcome": "USER_AUTHORIZED_TRIAL_ABORT",
                    "native_cleanup": "UNKNOWN",
                }
                if state.get("mode") in _m.TRIAL_MODES
                else {}
            ),
        }
        if state.get("mode") in _m.TRIAL_MODES:
            record["trial_completion_receipt"] = self.archive_trial_completion(state, record.copy())
            if self._trial_terminal_resume:
                self.release_trial_terminal_fence(state)
        if _m.post_deploy_rollback(state):
            record["transaction"] = state["transaction"]
        _m.c.atomic(self.server / "run/model-upgrade-result.json", record)
        _m.c.record(self.root, result, deployed=record["revision"])
        _m.log.info("model_upgrade_finished", extra={"result": result})
        if _m.post_deploy_rollback(state):
            _m.close_fingpt_rollback(self.home, state)
            return record
        if state.get("mode") in _m.TRIAL_MODES:
            (self.root / "transaction.json").unlink(missing_ok=True)
        else:
            (self.root / "transaction.json").unlink()
        _m.c.sync_directory(self.root)
        if state.get("mode") == _m.TRIAL_SUCCESSOR_MODE:
            from . import trial_successor as successor

            successor.restore_supervisor(self)
        if state.get("mode") in _m.TRIAL_MODES:
            (self.server / "run/gateway-upgrade.json").unlink(missing_ok=True)
        else:
            (self.server / "run/gateway-upgrade.json").unlink()
        _m.c.sync_directory(self.server / "run")
        return record
