"""Trial retirement, trial successor handoff, and trial Operations mixin."""

from __future__ import annotations

import sys


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def trial_primary_identity(home, expected, state):
    """Observe identity and readiness, preserving unknown trial activity as unknown."""
    _m = _facade()
    _m.c.clean(_m.Path(state["primary_project"]), expected)
    observed = _m.request_json(
        f"http://127.0.0.1:{state['config']['web_port']}/api/research/resident"
    )
    if observed.get("enabled") is not True or observed.get("revision") != expected:
        raise _m.UpdateBlocked("trial_retirement_primary_identity_unknown")
    return observed


def trial_rebind(source, config):
    """Only the explicitly authorized old Desktop to new Main Git identity pair."""
    _m = _facade()
    old = _m.Path("/Users/leon/Desktop/Projects/ResearchWorkbench/.git")
    new = _m.Path("/Users/leon/Developer/ResearchWorkbench-main/.git")
    if config["source_common"] != str(old):
        raise _m.UpdateBlocked("trial_retirement_source_transition_unknown")
    before = _m.repository_identity(old.parent, config["repository"])
    after = _m.repository_identity(source, config["repository"])
    if before["common"] != str(old) or after["common"] != str(new):
        raise _m.UpdateBlocked("trial_retirement_source_transition_unknown")
    return {"before": before, "after": after}


def validate_trial_rebind(state):
    _m = _facade()
    transition = state["source_transition"]
    if transition != _m.trial_rebind(
        _m.Path(transition["after"]["common"]).parent, state["config"]
    ):
        raise _m.UpdateBlocked("trial_retirement_source_transition_changed")
    for role, expected in transition.items():
        if (
            role not in {"before", "after"}
            or _m.repository_identity(
                _m.Path(expected["common"]).parent, state["config"]["repository"]
            )
            != expected
        ):
            raise _m.UpdateBlocked("trial_retirement_source_transition_changed")
    if (
        set(transition) != {"before", "after"}
        or transition["before"]["common"] != state["config"]["source_common"]
    ):
        raise _m.UpdateBlocked("trial_retirement_source_transition_changed")
    return {**state["config"], "source_common": transition["after"]["common"]}


def trial_successor_retry_receipt(home, path):
    """Read the one completed predecessor; never turn an arbitrary failure into retry authority."""
    _m = _facade()
    from . import trial_successor as successor

    expected = home / "resident/trial-retirements" / (successor.TRANSACTION + ".json")
    if _m.Path(path) != expected:
        raise _m.UpdateBlocked("trial_successor_retry_receipt_scope")
    raw, _ = successor._private(expected, _m.g.JOURNAL_MAX_BYTES + 65536)
    receipt = _m.json.loads(raw)
    previous = receipt.get("journal", {})
    if (
        receipt.get("version") != 1
        or receipt.get("kind") != "completed-trial-retirement"
        or receipt.get("mode") != _m.TRIAL_SUCCESSOR_MODE
        or receipt.get("transaction") != successor.TRANSACTION
        or receipt.get("previous") != _m.TRIAL_PREVIOUS
        or receipt.get("payload") != _m.TRIAL_PAYLOAD
        or receipt.get("result", {}).get("status") != "rolled_back"
        or receipt.get("result", {}).get("revision") != _m.TRIAL_PREVIOUS
        or previous.get("mode") != _m.TRIAL_SUCCESSOR_MODE
        or previous.get("transaction") != successor.TRANSACTION
        or previous.get("trial_retirement", {}).get("status") != "retired_offline"
        or previous.get("trial_retirement", {}).get("data_retirement_committed") is not True
    ):
        raise _m.UpdateBlocked("trial_successor_retry_receipt_invalid")
    successor.verify_handoff(home, previous)
    return receipt, {"path": str(expected), "sha256": _m.hashlib.sha256(raw).hexdigest()}


def verify_trial_successor_fresh(home, state, stage_value):
    """Bind an explicit new attempt to the immutable completed retirement and failed target."""
    _m = _facade()
    from . import trial_successor as successor

    retry = state["successor"]
    if (
        state.get("version") != 5
        or state.get("mode") != _m.TRIAL_SUCCESSOR_MODE
        or state.get("previous") != _m.TRIAL_PREVIOUS
        or state.get("target") != _m.TRIAL_PAYLOAD
        or state.get("transaction") == successor.TRANSACTION
        or str(_m.UUID(state.get("transaction", ""))) != state.get("transaction")
        or retry.get("origin") != "fresh_apply"
        or retry.get("observe_only") is not False
    ):
        raise _m.UpdateBlocked("trial_successor_fresh_scope")
    receipt, ref = _m.trial_successor_retry_receipt(
        home, retry.get("prior_receipt", {}).get("path", "")
    )
    if ref != retry["prior_receipt"] or retry.get("authorization_sha256") != state.get(
        "trial_authorization_sha256"
    ):
        raise _m.UpdateBlocked("trial_successor_fresh_receipt_changed")
    quarantine = home / "resident/quarantine.json"
    raw, _ = successor._private(quarantine)
    if _m.json.loads(raw) != {"sha": _m.TRIAL_PAYLOAD} or _m.hashlib.sha256(
        raw
    ).hexdigest() != retry.get("quarantine_sha256"):
        raise _m.UpdateBlocked("trial_successor_retry_quarantine_changed")
    if stage_value.get("executor_revision") != state.get("executor_revision"):
        raise _m.UpdateBlocked("trial_successor_fresh_executor_changed")
    # The original failed-candidate marker remains immutable for forensics.
    # Only this explicit, qualified attempt may proceed; automatic retry stays denied.
    return receipt


def trial_successor_retry_preflight(home, path):
    _m = _facade()
    from . import trial_retirement as trial
    from . import trial_successor as successor

    receipt, reference = _m.trial_successor_retry_receipt(home, path)
    trial.validate_retired(
        home, receipt["journal"]["trial_retirement"], transaction=successor.TRANSACTION
    )
    raw, _ = successor._private(home / "resident/quarantine.json")
    if _m.json.loads(raw) != {"sha": _m.TRIAL_PAYLOAD}:
        raise _m.UpdateBlocked("trial_successor_retry_quarantine_changed")
    _m.log.info(
        "trial_successor_explicit_retry_admitted prior_transaction=%s", successor.TRANSACTION
    )
    return {
        "origin": "fresh_apply",
        "observe_only": False,
        "prior_receipt": reference,
        "quarantine_sha256": _m.hashlib.sha256(raw).hexdigest(),
    }


def handoff_trial(home, source, *, expected_sha256, expected_identity):
    """Explicit stage/resume of the one predecessor; never adopt an unknown process."""
    _m = _facade()
    from . import trial_successor as successor

    if _m.sys.platform != "darwin":
        raise _m.UpdateBlocked("model_upgrade_macos_only")
    if (
        not _m.re.fullmatch(r"[a-f0-9]{64}", expected_sha256 or "")
        or len(expected_identity) != 2
        or any(type(value) is not int or value < 0 for value in expected_identity)
    ):
        raise _m.UpdateBlocked("trial_successor_predecessor_binding_required")
    root, config = _m.c.configured(home)
    _m.c.environment(home, config)
    successor.activate_handoff_source(home)
    from app.research_web.service_manager import WebServiceManager

    server = home / "server"
    with _m.ExitStack() as stack:
        for directory, name in (
            (root, "supervisor.lock"),
            (root, "admission.lock"),
            (server / "run", "operator.lock"),
        ):
            stack.enter_context(_m.file_lock(directory, name, exclusive=True))
        raw, identity = successor._private(
            server / "run/gateway-upgrade.json", _m.g.JOURNAL_MAX_BYTES
        )
        state = _m.json.loads(raw)
        committed = state.get("version") == 5 and state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
        if committed:
            successor.verify_handoff(home, state)
            intent = successor.reference(
                state["successor"]["handoff"],
                root / "handoffs" / successor.TRANSACTION / "intent.json",
                _m.g.JOURNAL_MAX_BYTES,
            )
            original_identity = intent["predecessor_identity"]
            if intent["predecessor"]["sha256"] != expected_sha256 or [
                original_identity["dev"],
                original_identity["ino"],
            ] != list(expected_identity):
                raise _m.UpdateBlocked("trial_successor_predecessor_changed")
            _m.validate_state(home, state, executor_source=source)
        else:
            if _m.hashlib.sha256(raw).hexdigest() != expected_sha256 or [
                identity["dev"],
                identity["ino"],
            ] != list(expected_identity):
                raise _m.UpdateBlocked("trial_successor_predecessor_changed")
            successor._verify_legacy(home, state)
        manager = WebServiceManager(
            project_root=_m.Path(state["primary_project"]),
            data_root=home / "research-web",
            python=str(_m.Path(state["primary_project"]) / ".venv/bin/python"),
            node=config["node"],
            web_port=config["web_port"],
            runtime_port=config["runtime_port"],
        )
        fence = stack.enter_context(
            _m.BirthFence(
                server,
                state["gateway_config"]["binding"]["primary_user_id"],
                resume=(server / "run/birth-fence.json").exists(),
                transaction=state["transaction"],
            )
        )
        fence.retain = True
        lease = stack.enter_context(manager._installation_start_scope())
        ops = _m.Operations(home, state, manager, lease, fence)
        if not committed:
            successor.exclusions(ops, stopped=False)
            github = (
                _m.GitHubEvidence(
                    _m.Path(config["gh"]),
                    config["repository"],
                    _m.Path(_m.validate_trial_rebind(state)["source_common"]),
                )
                if source is not None
                else None
            )
            candidate = successor.stage_or_resume(
                ops,
                source,
                github,
                expected_sha256=expected_sha256,
                expected_identity=expected_identity,
            )
            quiet = successor.quiesce_supervisor(ops, expected_sha256)
            successor.drain_primary(ops, expected_sha256)
            successor.commit(
                ops,
                candidate,
                expected_journal_sha256=expected_sha256,
                expected_journal_identity=expected_identity,
                quiesced=quiet,
            )
            _m.validate_state(home, state, executor_source=source)
        if state.get("trial_terminal_intent") is None:
            successor.accept(ops)
        return _m.execute(ops, state, recovering=True)


class _TrialOperationsMixin:
    def require_confirmed_successor_spawn(self):
        _m = _facade()
        if self.state.get("mode") == _m.TRIAL_SUCCESSOR_MODE and any(
            row.get("status") == "pending"
            for row in self.state.get("successor", {}).get("spawn_attempts", [])
        ):
            raise _m.UpdateBlocked("trial_successor_spawn_identity_unconfirmed")

    def begin_successor_spawn(self, roles, *, previous):
        """Persist acceptance uncertainty before any v2 service spawn or bootstrap."""
        _m = _facade()
        if self.state.get("mode") != _m.TRIAL_SUCCESSOR_MODE:
            return
        attempts = self.state["successor"].setdefault("spawn_attempts", [])
        if any(row.get("status") == "pending" for row in attempts):
            raise _m.UpdateBlocked("trial_successor_spawn_identity_unconfirmed")
        if len(attempts) >= 8:
            raise _m.UpdateBlocked("trial_successor_spawn_budget_exhausted")
        attempts.append(
            {
                "id": _m.uuid4().hex,
                "roles": list(roles),
                "previous": previous,
                "status": "pending",
                "phase": self.state["phase"],
            }
        )
        _m.g.journal_preflight(self.state)
        self.checkpoint(self.state, self.state["phase"])
        _m.log.info("trial_successor_spawn_intent_persisted roles=%s", ",".join(roles))

    def confirm_successor_spawn(self, roles):
        _m = _facade()
        if self.state.get("mode") != _m.TRIAL_SUCCESSOR_MODE:
            return
        for attempt in self.state.get("successor", {}).get("spawn_attempts", []):
            if attempt.get("status") == "pending":
                if set(attempt.get("roles", [])) != set(roles):
                    raise _m.UpdateBlocked("trial_successor_spawn_scope_changed")
                attempt["status"] = "identity_confirmed"

    def capture_trial_processes(self, roles=("web", "runtime", "gateway")):
        _m = _facade()
        from research_workbench_entrypoint.web_contract import probe_process, signature_matches_argv

        identities = dict(self.state.get("trial_processes", {}))
        original_identities = _m.copy.deepcopy(identities)
        processes = {p.role: p for p in self.manager._processes()}
        probes = list(self.manager._service_probes())
        if {p.role for p in probes} != {"web", "runtime"}:
            raise _m.UpdateBlocked("trial_retirement_process_unknown")
        for probe in probes:
            if probe.role not in roles:
                continue
            if (
                probe.process != "alive"
                or probe.ownership != "owned"
                or probe.port_state != "listening"
            ):
                raise _m.UpdateBlocked("trial_retirement_process_unknown")
            original = self.manager._probe_state(processes[probe.role])
            observed = probe_process(probe.pid)
            if (
                original.state != "valid"
                or original.pid != probe.pid
                or observed.state != "alive"
                or observed.issue is not None
                or observed.started_at is None
                or not signature_matches_argv(original.signature, observed.argv)
            ):
                raise _m.UpdateBlocked("trial_retirement_process_unknown")
            identities[probe.role] = self.trial_process_identity(probe.pid, observed)
        if "gateway" in roles:
            pid = _m.g.job_pid()
            if (
                pid is None
                or not self.loaded_job_matches(_m.g.job_state() or "")
                or _m.g.listener_pids() != {pid}
            ):
                raise _m.UpdateBlocked("trial_retirement_gateway_unknown")
            observed = probe_process(pid)
            expected = _m.plistlib.loads(_m.Path(self.state["gateway_plist"]).read_bytes())[
                "ProgramArguments"
            ]
            if tuple(expected[1:]) != (observed.argv or ())[1:] or _m.g.native_image(
                pid
            ) != _m.g.native_image(_m.os.getpid()):
                raise _m.UpdateBlocked("trial_retirement_gateway_argv_unknown")
            identities["gateway"] = self.trial_process_identity(pid, observed)
        changed_roles = {
            role for role in roles if identities.get(role) != original_identities.get(role)
        }
        self.state["trial_signal_intents"] = [
            value
            for value in self.state.get("trial_signal_intents", [])
            if value.split(":", 1)[0] not in changed_roles
        ]
        self.state["trial_processes"] = identities
        self.confirm_successor_spawn(roles)
        if self.lease is not None:
            self.checkpoint(self.state, self.state["phase"])

    def trial_process_identity(self, pid, observed):
        _m = _facade()
        if (
            observed.state != "alive"
            or observed.issue is not None
            or observed.started_at is None
            or not observed.argv
            or int(_m.g.run(["/bin/ps", "-p", str(pid), "-o", "uid="]).strip()) != _m.os.getuid()
        ):
            raise _m.UpdateBlocked("trial_retirement_process_unknown")
        full_signature = _m.g.process(pid)
        if not full_signature:
            raise _m.UpdateBlocked("trial_retirement_process_signature_unknown")
        return {
            "pid": pid,
            "birth": observed.started_at,
            "argv": list(observed.argv),
            "signature": full_signature,
            "image": str(_m.g.native_image(pid)),
            "uid": _m.os.getuid(),
        }

    def trial_unknown(self, role, observed, *, observed_pids=()):
        """Keep the original start intent and identity; never adopt a crash-window PID."""
        _m = _facade()
        phase = self.state.get("phase", "unprepared")
        identity = self.state.get("trial_processes", {}).get(role, {})
        self.state["trial_unknown_observation"] = {
            "role": role,
            "phase": phase,
            "expected_pid": identity.get("pid"),
            "observed_pids": list(observed_pids),
            "observed_state": observed.state,
            "observed_birth": getattr(observed, "started_at", None),
            "observed_argv_sha256": _m.hashlib.sha256(
                _m.json.dumps(
                    list(getattr(observed, "argv", None) or ()), separators=(",", ":")
                ).encode()
            ).hexdigest(),
            "disposition": "UNKNOWN_MANUAL_RECONCILIATION_REQUIRED",
        }
        if self.fence is not None:
            self.fence.retain = True
        journal = self.server / "run/gateway-upgrade.json"
        if journal.is_file() and not journal.is_symlink():
            from . import trial_retirement as trial

            for path in (
                self.root / "supervisor.lock",
                self.root / "admission.lock",
                self.server / "run/operator.lock",
            ):
                trial._held(path)
            _m.g.write_upgrade_journal(journal, self.state)
        _m.log.error(
            "trial_retirement_process_unknown role=%s phase=%s manual_reconciliation_required=true",
            role,
            phase,
        )
        raise _m.UpdateBlocked("trial_retirement_unknown:" + role + ":" + phase)

    def check_trial_processes(self):
        _m = _facade()
        from research_workbench_entrypoint.web_contract import (
            PROCESS_START_TOLERANCE_SECONDS,
            listener_pids,
            probe_process,
            signature_matches_argv,
        )

        state = self.state
        if state.get("mode") == _m.TRIAL_SUCCESSOR_MODE and any(
            row.get("status") == "pending"
            for row in state.get("successor", {}).get("spawn_attempts", [])
        ):
            raise _m.UpdateBlocked("trial_successor_spawn_identity_unconfirmed")
        if (
            state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
            and state.get("successor", {}).get("observe_only") is True
            and state.get("phase")
            in {"rollback_gateway", "rollback_primary", "restore_sources_and_wheel"}
        ):
            from . import trial_successor as successor

            successor.observe_stopped(self)
            return
        if state.get("mode") not in _m.TRIAL_MODES or state.get("target") != _m.TRIAL_PAYLOAD:
            raise _m.UpdateBlocked("trial_retirement_profile_changed")
        _m.validate_trial_rebind(state)
        home_info = self.home.lstat()
        if [home_info.st_dev, home_info.st_ino] != state["trial_authorization"]["home_identity"]:
            raise _m.UpdateBlocked("trial_retirement_home_changed")
        _m.g.no_private_processes(self.server)
        for role in ("primary", "gateway"):
            project = _m.Path(state[role + "_project"])
            if [project.stat().st_dev, project.stat().st_ino] != state[role + "_identity"]:
                raise _m.UpdateBlocked("trial_retirement_root_changed")
            _m.verify_release_repository(state, role)
        if _m.c.digest(_m.Path(state["gateway_plist"])) != state["gateway_plist_sha256"]:
            raise _m.UpdateBlocked("trial_retirement_gateway_job_changed")
        identities = state.get("trial_processes", {})
        if set(identities) != {"web", "runtime", "gateway"}:
            raise _m.UpdateBlocked("trial_retirement_process_unknown")
        processes = {p.role: p for p in self.manager._processes()}
        for role, identity in identities.items():
            pid = identity["pid"]
            observed = probe_process(pid)
            if observed.state != "missing":
                try:
                    matches = self.trial_process_identity(pid, observed) == identity
                except (_m.UpdateBlocked, OSError, ValueError):
                    matches = False
                if not matches:
                    self.trial_unknown(role, observed)
            if role == "gateway":
                listeners = _m.g.listener_pids()
                loaded = _m.g.job_state()
                if (
                    listeners - {pid}
                    or (observed.state != "missing" and (loaded is None or _m.g.job_pid() != pid))
                    or (loaded is not None and not self.loaded_job_matches(loaded))
                    or _m.g.job_pid() not in (None, pid)
                ):
                    self.trial_unknown(role, observed)
            else:
                process = processes[role]
                listeners = listener_pids(process.port)
                if listeners.state not in {"closed", "listening"} or set(listeners.pids) - {pid}:
                    self.trial_unknown(role, observed, observed_pids=listeners.pids)
                original = self.manager._probe_state(process)
                if original.pid not in (None, pid) or (
                    observed.state != "missing"
                    and (
                        original.state != "valid"
                        or original.started_at is None
                        or abs(original.started_at - identity["birth"])
                        > PROCESS_START_TOLERANCE_SECONDS
                        or not signature_matches_argv(original.signature, tuple(identity["argv"]))
                    )
                ):
                    self.trial_unknown(
                        role,
                        observed,
                        observed_pids=(() if original.pid is None else (original.pid,)),
                    )

    def assert_trial_control_scope(self):
        _m = _facade()
        from . import trial_retirement as trial

        for path in (
            self.root / "supervisor.lock",
            self.root / "admission.lock",
            self.server / "run/operator.lock",
        ):
            trial._held(path)
        self.manager._assert_installation_scope(self.lease)
        if (
            self.fence is None
            or self.fence.retain is not True
            or not (self.root / "transaction.json").is_file()
        ):
            raise _m.UpdateBlocked("trial_retirement_control_scope_required")
        _m.validate_configuration(self.home, self.state)

    def trial_signal(self, role, number):
        _m = _facade()
        from research_workbench_entrypoint.web_contract import probe_process

        self.assert_trial_control_scope()
        if number not in (_m.signal.SIGTERM, _m.signal.SIGKILL) or (
            number == _m.signal.SIGKILL
            and role + ":" + str(_m.signal.SIGTERM)
            not in self.state.get("trial_signal_intents", [])
        ):
            raise _m.UpdateBlocked("trial_retirement_signal_sequence_invalid")
        self.check_trial_processes()
        identity = self.state["trial_processes"][role]
        if probe_process(identity["pid"]).state == "missing":
            return
        _m.g.no_children(identity["pid"])
        key = role + ":" + str(number)
        attempted = self.state.setdefault("trial_signal_intents", [])
        if key in attempted:
            raise _m.MaintenanceBusy("trial_retirement_signal_outcome_unknown")
        attempted.append(key)
        self.state["trial_outcome"] = "USER_AUTHORIZED_TRIAL_ABORT"
        self.checkpoint(self.state, self.state["phase"])
        self.assert_trial_control_scope()
        self.check_trial_processes()
        _m.g.no_children(identity["pid"])
        _m.os.kill(identity["pid"], number)
        _m.log.warning("trial_retirement_authorized_abort role=%s signal=%s", role, number)

    def retire_trial_process(self, role):
        _m = _facade()
        from research_workbench_entrypoint.web_contract import probe_process

        pid = self.state["trial_processes"][role]["pid"]
        if probe_process(pid).state == "missing":
            return
        if role + ":" + str(_m.signal.SIGTERM) not in self.state.get("trial_signal_intents", []):
            self.trial_signal(role, _m.signal.SIGTERM)
        for number, seconds in ((_m.signal.SIGTERM, 10), (_m.signal.SIGKILL, 5)):
            deadline = _m.time.monotonic() + seconds
            while probe_process(pid).state != "missing":
                self.check_trial_processes()
                if _m.time.monotonic() >= deadline:
                    break
                _m.time.sleep(0.1)
            if probe_process(pid).state == "missing":
                return
            if number == _m.signal.SIGTERM and role + ":" + str(
                _m.signal.SIGKILL
            ) not in self.state.get("trial_signal_intents", []):
                self.trial_signal(role, _m.signal.SIGKILL)
        raise _m.MaintenanceBusy("trial_retirement_process_not_retired")

    def stop_trial_gateway(self):
        _m = _facade()
        self.assert_trial_control_scope()
        self.retire_trial_process("gateway")
        self.check_trial_processes()
        if _m.g.job_state() is not None:
            self.assert_trial_control_scope()
            self.check_trial_processes()
            _m.g.bootout_after_drain(_m.Path(self.state["gateway_plist"]))
        if _m.g.job_state() is not None or _m.g.listener_pids():
            raise _m.MaintenanceBusy("trial_retirement_gateway_not_retired")

    def stop_trial_primary(self):
        _m = _facade()
        self.require_confirmed_successor_spawn()
        if (
            self.state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
            and self.state.get("successor", {}).get("origin") == "fresh_apply"
        ):
            from . import trial_successor as successor

            successor.stop_fresh_primary(self)
            return
        if (
            self.state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
            and self.state.get("successor", {}).get("observe_only") is True
        ):
            from . import trial_successor as successor

            successor.observe_stopped(self)
            return
        for role in ("web", "runtime"):
            self.retire_trial_process(role)
        from . import trial_retirement as trial

        trial.stopped(self)

    def verify_preservation(self, previous):
        _m = _facade()
        if self.state.get("mode") not in _m.TRIAL_MODES:
            _m.g.preserved(self.home, self.state["before"])
            return
        from . import trial_retirement as trial

        before = self.state["before"]
        record = self.state.get("trial_retirement")
        if record is not None:
            before = trial.preservation_baseline(before, record)
        discarded = record is not None and record.get("data_retirement_committed") is True
        expected = trial.preservation_delta(before) if discarded or not previous else before
        _m.g.preserved(self.home, expected)
        asset = (
            record["stopped_asset_index"]
            if record is not None
            else self.state["asset_index_before"]
        )
        if _m.asset_index_snapshot(self.home) != (
            trial.asset_delta(asset, record) if discarded or not previous else asset
        ):
            raise _m.UpdateBlocked("trial_retirement_non_session_data_changed")

    def trial_archive_options(self):
        _m = _facade()
        if self.state.get("mode") != _m.TRIAL_SUCCESSOR_MODE:
            return {}
        from . import trial_successor as successor

        successor.verify_handoff(self.home, self.state)
        return {"archive_policy": "rename-only-v2"}

    def archive_trial_completion(self, state, result):
        """Publish an immutable full receipt before removing recoverable ownership."""
        _m = _facade()
        from . import trial_discard_backup as backup
        from . import trial_retirement as trial

        if state.get("mode") not in _m.TRIAL_MODES or result["status"] not in {
            "deployed",
            "rolled_back",
        }:
            raise _m.UpdateBlocked("trial_retirement_completion_scope_invalid")
        transaction = state["transaction"]
        if str(_m.UUID(transaction)) != transaction:
            raise _m.UpdateBlocked("trial_retirement_completion_transaction_invalid")
        trial.validate_retired(self.home, state["trial_retirement"], transaction=transaction)
        self.verify_preservation(result["status"] == "rolled_back")
        retirement = state["trial_retirement"]
        point = _m.Path(retirement["backup"]["backup"])
        if point.parent != _m.Path(state["trial_backup_parent"]) or not _m.re.fullmatch(
            r"[a-f0-9]{32}", point.name
        ):
            raise _m.UpdateBlocked("trial_retirement_completion_backup_scope_invalid")
        saved_raw, _ = backup._read(point / "manifest.json", backup.RECORD_LIMIT)
        if _m.hashlib.sha256(saved_raw).hexdigest() != retirement["backup"]["manifest_sha256"]:
            raise _m.UpdateBlocked("trial_retirement_completion_backup_changed")
        saved = _m.json.loads(saved_raw)
        allowed = {"server/accounts.sqlite3", "server/resident.json"}
        for row in retirement["plan"]:
            if row["index_present"]:
                allowed.add(row["index"])
            if row["catalog_present"]:
                allowed.add(str(_m.Path(row["index"]).parent / "report-workflows/catalog.json"))
        if set(saved["files"]) != allowed:
            raise _m.UpdateBlocked("trial_retirement_completion_backup_changed")
        total = 0
        for relative, expected in saved["files"].items():
            path = _m.Path(relative)
            if path.is_absolute() or ".." in path.parts:
                raise _m.UpdateBlocked("trial_retirement_completion_backup_scope_invalid")
            data, actual = backup._read(point / path, backup.MAX_ASSET_INDEX_BYTES)
            total += len(data)
            if total > backup.MAX_TOTAL_BYTES or any(
                actual[key] != expected[key] for key in ("sha256", "size", "mode")
            ):
                raise _m.UpdateBlocked("trial_retirement_completion_backup_changed")
        receipt = {
            "version": 1,
            "kind": "completed-trial-retirement",
            "mode": state["mode"],
            "transaction": transaction,
            "previous": state["previous"],
            "payload": state["target"],
            "executor_revision": state["executor_revision"],
            "result": result,
            "manual_data_restore": "OFFLINE_FENCED_ONLY_NO_SERVICE_START",
            "journal": {
                key: value for key, value in state.items() if key != "trial_terminal_intent"
            },
        }
        raw = _m.json.dumps(
            receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode()
        if len(raw) > _m.g.JOURNAL_MAX_BYTES + 65536:
            raise _m.UpdateBlocked("trial_retirement_completion_oversized")
        name = transaction + ".json"
        intent = {"result": result["status"], "sha256": _m.hashlib.sha256(raw).hexdigest()}
        previous_intent = state.get("trial_terminal_intent")
        if previous_intent is not None and previous_intent != intent:
            raise _m.UpdateBlocked("trial_retirement_terminal_intent_conflict")
        if previous_intent is None:
            state["trial_terminal_intent"] = intent
            # This immutable-byte commitment precedes publishing the receipt.
            _m.g.write_upgrade_journal(self.server / "run/gateway-upgrade.json", state)
        try:
            with backup._anchored_parent(self.root) as (parent, _chain):
                try:
                    _m.os.mkdir("trial-retirements", mode=0o700, dir_fd=parent)
                    _m.os.fsync(parent)
                except FileExistsError:
                    pass
                directory = backup._open_child(parent, "trial-retirements", create=False)
                temporary, fd = ".receipt-" + _m.uuid4().hex, None
                identity = None
                try:
                    try:
                        existing, mode = backup._read_at(directory, name, len(raw) + 1)
                    except FileNotFoundError:
                        fd = _m.os.open(
                            temporary,
                            _m.os.O_WRONLY | _m.os.O_CREAT | _m.os.O_EXCL | _m.os.O_NOFOLLOW,
                            0o600,
                            dir_fd=directory,
                        )
                        opened = _m.os.fstat(fd)
                        identity = (opened.st_dev, opened.st_ino)
                        view = memoryview(raw)
                        while view:
                            count = _m.os.write(fd, view)
                            if count <= 0:
                                raise _m.UpdateBlocked("trial_retirement_completion_write_failed")
                            view = view[count:]
                        _m.os.fchmod(fd, 0o600)
                        _m.os.fsync(fd)
                        try:
                            _m.os.link(
                                temporary,
                                name,
                                src_dir_fd=directory,
                                dst_dir_fd=directory,
                                follow_symlinks=False,
                            )
                        except FileExistsError:
                            pass
                        info = _m.os.stat(temporary, dir_fd=directory, follow_symlinks=False)
                        if (info.st_dev, info.st_ino) != identity:
                            raise _m.UpdateBlocked("trial_retirement_completion_changed")
                        _m.os.unlink(temporary, dir_fd=directory)
                        identity = None
                        _m.os.fsync(directory)
                        existing, mode = backup._read_at(directory, name, len(raw) + 1)
                    info = _m.os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if (
                        existing != raw
                        or mode != 0o600
                        or info.st_uid != _m.os.getuid()
                        or info.st_nlink != 1
                    ):
                        raise _m.UpdateBlocked("trial_retirement_completion_conflict")
                    final_fd = _m.os.open(name, _m.os.O_RDONLY | _m.os.O_NOFOLLOW, dir_fd=directory)
                    try:
                        final_info = _m.os.fstat(final_fd)
                        if (final_info.st_dev, final_info.st_ino) != (info.st_dev, info.st_ino):
                            raise _m.UpdateBlocked("trial_retirement_completion_changed")
                        _m.os.fsync(final_fd)
                    finally:
                        _m.os.close(final_fd)
                    _m.os.fsync(directory)
                    _m.os.fsync(parent)
                    linked = _m.os.stat("trial-retirements", dir_fd=parent, follow_symlinks=False)
                    opened = _m.os.fstat(directory)
                    if (linked.st_dev, linked.st_ino) != (opened.st_dev, opened.st_ino):
                        raise _m.UpdateBlocked("trial_retirement_completion_directory_changed")
                finally:
                    if fd is not None:
                        _m.os.close(fd)
                    if identity is not None:
                        current = _m.os.stat(temporary, dir_fd=directory, follow_symlinks=False)
                        if (current.st_dev, current.st_ino) == identity:
                            _m.os.unlink(temporary, dir_fd=directory)
                            _m.os.fsync(directory)
                    _m.os.close(directory)
        except (OSError, backup.TrialBackupBlocked) as error:
            _m.log.error(
                "trial_retirement_completion_archive_failed error_type=%s", type(error).__name__
            )
            raise _m.UpdateBlocked("trial_retirement_completion_archive_failed") from error
        _m.log.info("trial_retirement_completion_archived transaction=%s", transaction)
        return {
            "path": str(self.root / "trial-retirements" / name),
            "sha256": _m.hashlib.sha256(raw).hexdigest(),
        }

    def release_trial_terminal_fence(self, state):
        """Release only the exact BirthFence acquired by this controlled invocation."""
        _m = _facade()
        fence = self.fence
        expected = self._trial_owned_birth_journal
        if (
            not isinstance(fence, _m.BirthFence)
            or not fence.owns_journal
            or fence.root != self.server
            or fence.transaction != state["transaction"]
            or expected is None
            or _m.read_json(fence.journal) != expected
        ):
            raise _m.UpdateBlocked("trial_retirement_terminal_fence_changed")
        try:
            fence.release_database()
            fence.retain = False
            fence.__exit__(None, None, None)
            if fence.journal.exists() or fence.journal.is_symlink():
                raise _m.UpdateBlocked("trial_retirement_terminal_fence_not_released")
            for slot in expected["slots"]:
                for path in (
                    self.server / "run" / slot["stage"],
                    self.server / "users" / slot["user"] / "state/owner.json",
                ):
                    if path.exists() or path.is_symlink():
                        raise _m.UpdateBlocked("trial_retirement_terminal_fence_not_released")
            fence.owns_journal = False
        except Exception:
            fence.retain = True
            _m.log.exception("trial_retirement_terminal_fence_release_failed")
            raise

    def recover_trial_terminal(self, state):
        """An intended terminal result resumes finalization, never reverse actions."""
        _m = _facade()
        from . import trial_discard_backup as backup

        transaction = state.get("transaction")
        if not isinstance(transaction, str):
            return None
        if str(_m.UUID(transaction)) != transaction:
            raise _m.UpdateBlocked("trial_retirement_completion_transaction_invalid")
        path = self.root / "trial-retirements" / (transaction + ".json")
        intent = state.get("trial_terminal_intent")
        present = path.exists() or path.is_symlink()
        if intent is None and not present:
            return None
        if (
            not isinstance(intent, dict)
            or set(intent) != {"result", "sha256"}
            or intent["result"] not in {"deployed", "rolled_back"}
            or not _m.re.fullmatch(r"[a-f0-9]{64}", intent["sha256"])
        ):
            raise _m.UpdateBlocked("trial_retirement_terminal_intent_invalid")
        if self.fence is not None:
            self.fence.retain = True
        if present:
            raw, identity = backup._read(path, _m.g.JOURNAL_MAX_BYTES + 65536)
            if (
                identity["mode"] != 0o600
                or path.lstat().st_nlink != 1
                or _m.hashlib.sha256(raw).hexdigest() != intent["sha256"]
            ):
                raise _m.UpdateBlocked("trial_retirement_terminal_receipt_changed")
            receipt = _m.json.loads(raw)
            expected_state = {
                key: value for key, value in state.items() if key != "trial_terminal_intent"
            }
            if (
                receipt.get("mode") != state["mode"]
                or receipt.get("transaction") != transaction
                or receipt.get("journal") != expected_state
                or receipt.get("executor_revision") != state["executor_revision"]
                or receipt.get("payload") != state["target"]
                or receipt.get("previous") != state["previous"]
                or receipt.get("result", {}).get("status") != intent["result"]
            ):
                raise _m.UpdateBlocked("trial_retirement_terminal_receipt_changed")
        # Re-verify the exact running revision and fenced private health before
        # touching final records. This performs no stop, spawn, model or restore.
        self.verify(intent["result"] == "rolled_back")
        self._trial_terminal_resume = True
        try:
            return self.finish(state, intent["result"])
        finally:
            self._trial_terminal_resume = False
