"""High-level operate orchestration and CLI entrypoint for resident upgrades."""

from __future__ import annotations

import sys


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def operate(
    home,
    source=None,
    *,
    recovering=False,
    mode="reviewed-model-providers-v1",
    end_weekly_waiting=False,
    weekly_monitoring_action=None,
    trial_manifest=None,
    trial_manifest_sha256=None,
    trial_backup_parent=None,
    trial_terminal_receipt=None,
    rollback_target=None,
    expected_previous=None,
    expected_target=None,
    expected_baseline=None,
    discard_fingpt_history=False,
):
    _m = _facade()
    if expected_baseline is not None and (mode != _m.REVIEWED_MODE or recovering):
        raise _m.UpdateBlocked("reviewed_upgrade_baseline_drift_forbidden")
    if discard_fingpt_history and (mode != _m.REVIEWED_MODE or recovering):
        raise _m.UpdateBlocked("fingpt_discard_requires_reviewed_upgrade")
    dynamic = mode == _m.REVIEWED_MODE or (
        mode == _m.FINGPT_MODE and (expected_previous is not None or expected_target is not None)
    )
    if dynamic and not recovering:
        if (
            source is None
            or not isinstance(expected_previous, str)
            or not _m.g.SHA.fullmatch(expected_previous)
            or not isinstance(expected_target, str)
            or not _m.g.SHA.fullmatch(expected_target)
            or expected_previous == expected_target
        ):
            raise _m.UpdateBlocked("reviewed_upgrade_arguments_invalid")
    elif expected_previous is not None or expected_target is not None:
        raise _m.UpdateBlocked("reviewed_upgrade_arguments_forbidden")
    if rollback_target is not None and (
        recovering or mode not in {_m.FINGPT_MODE, _m.LOCAL_KNOWLEDGE_MODE} or source is not None
    ):
        prefix = "local_knowledge" if mode == _m.LOCAL_KNOWLEDGE_MODE else "fingpt"
        raise _m.UpdateBlocked(f"{prefix}_rollback_arguments_invalid")
    if trial_terminal_receipt is not None and (recovering or mode != _m.TRIAL_SUCCESSOR_MODE):
        raise _m.UpdateBlocked("trial_successor_retry_flags_forbidden")
    if not recovering and mode == _m.TRIAL_SUCCESSOR_MODE and trial_terminal_receipt is None:
        raise _m.UpdateBlocked("trial_successor_retry_receipt_required")
    if (end_weekly_waiting or weekly_monitoring_action is not None) and (
        recovering or mode not in {_m.ETF_WEEKLY_ADMISSION_MODE, _m.ETF_WEEKLY_ADMISSION_V2_MODE}
    ):
        raise _m.UpdateBlocked("weekly_monitoring_flags_forbidden")
    if (
        not recovering
        and mode in {_m.ETF_WEEKLY_ADMISSION_MODE, _m.ETF_WEEKLY_ADMISSION_V2_MODE}
        and (end_weekly_waiting is not True or weekly_monitoring_action is None)
    ):
        raise _m.UpdateBlocked("weekly_monitoring_authorization_required")
    trial_flags = (trial_manifest, trial_manifest_sha256, trial_backup_parent)
    if any(value is not None for value in trial_flags) and (
        recovering or mode not in _m.TRIAL_MODES
    ):
        raise _m.UpdateBlocked("trial_retirement_flags_forbidden")
    if not recovering and mode in _m.TRIAL_MODES and any(value is None for value in trial_flags):
        raise _m.UpdateBlocked("trial_retirement_authorization_required")
    previous = _m.previous_for(mode, expected_previous)
    if _m.sys.platform != "darwin":
        raise _m.UpdateBlocked("model_upgrade_macos_only")
    root, config = _m.c.configured(home)
    if (
        config.get("artifact") != str(root / "controller.pyz")
        or config.get("artifact_sha256") != _m.CONTROLLER_SHA256
    ):
        raise _m.UpdateBlocked("model_upgrade_controller_unreviewed")
    _m.c.environment(home, config)
    server = home / "server"
    _m.g.private_root(server / "run")
    journal = server / "run/gateway-upgrade.json"
    with _m.ExitStack() as stack:
        stack.enter_context(_m.file_lock(root, "supervisor.lock", exclusive=True))
        stack.enter_context(_m.file_lock(root, "admission.lock", exclusive=True))
        stack.enter_context(_m.file_lock(server / "run", "operator.lock", exclusive=True))
        if recovering:
            if not journal.exists():
                weekly_intent = server / "run/weekly-monitoring-intent.json"
                weekly_receipt = server / "run/weekly-monitoring-receipt.json"
                intent_present, receipt_present = _m._weekly_record_presence(
                    weekly_intent, weekly_receipt
                )
                if intent_present and not receipt_present:
                    raise _m.UpdateBlocked("weekly_monitoring_action_receipt_pending")
                if intent_present and receipt_present:
                    _m.weekly_monitoring_bridge(
                        home, {"transaction": "no-upgrade-journal"}, None, recovering=True
                    )
                    return {"status": "not_required", "weekly_monitoring": "verified"}
                return {"status": "not_required"}
            state = _m.g.read_upgrade_journal(journal)
            _m.validate_state(home, state)
            completed_rollback = _m.resume_fingpt_rollback_completion(home, state)
            if completed_rollback is not None:
                return completed_rollback
            previous = _m.previous_for(state["mode"], state.get("previous"))
            # BirthFence journals describe both staged and releasing slots.
            # Its own identity-checked recovery handles these intermediate
            # states, before the activity probe interprets owner records.
            _m.BirthFence.recover(server, expected=state["transaction"])
        elif rollback_target is not None:
            if any(
                _m.os.path.lexists(path)
                for path in (journal, root / "transaction.json", server / "run/birth-fence.json")
            ):
                raise _m.UpdateBlocked("model_upgrade_recovery_required")
            state = (
                _m.load_local_knowledge_rollback(home, config, rollback_target)
                if mode == _m.LOCAL_KNOWLEDGE_MODE
                else _m.load_fingpt_rollback(home, config, rollback_target)
            )
        else:
            if journal.exists() or (root / "transaction.json").exists():
                raise _m.UpdateBlocked("model_upgrade_recovery_required")
            retry = (
                _m.trial_successor_retry_preflight(home, trial_terminal_receipt)
                if mode == _m.TRIAL_SUCCESSOR_MODE
                else None
            )
            if source is None:
                raise _m.UpdateBlocked("model_upgrade_source_required")
            expected_acceptance = previous if expected_baseline is None else expected_baseline
            if dynamic and config.get("baseline") != expected_acceptance:
                raise _m.UpdateBlocked("reviewed_upgrade_previous_changed")
            executor_revision = _m.c.git(source, "rev-parse", "HEAD")
            target = _m.TRIAL_PAYLOAD if mode in _m.TRIAL_MODES else executor_revision
            if dynamic and target != expected_target:
                raise _m.UpdateBlocked("reviewed_upgrade_target_changed")
            _m.validate_executor(source, executor_revision)
            source_transition = _m.trial_rebind(source, config) if mode in _m.TRIAL_MODES else None
            source_repository = (
                _m.repository_identity(source, config["repository"]) if dynamic else None
            )
            if _m.c.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir") != (
                source_transition["after"]["common"]
                if source_transition
                else (source_repository["common"] if source_repository else config["source_common"])
            ):
                raise _m.UpdateBlocked("model_upgrade_source_changed")
            reviewed = (
                _m.review(source, target, mode, previous)
                if dynamic
                else (_m.review(source, target, mode) if mode not in _m.TRIAL_MODES else None)
            )
            if _m.c.digest(root / "controller.pyz") != _m.CONTROLLER_SHA256:
                raise _m.UpdateBlocked("model_upgrade_controller_unreviewed")
            with _m.zipfile.ZipFile(root / "controller.pyz") as original:
                if (
                    _m.hashlib.sha256(original.read("resident/controller.py")).hexdigest()
                    != _m.CONTROLLER_MODULE_SHA256
                ):
                    raise _m.UpdateBlocked("model_upgrade_controller_unreviewed")
            _m.verify_serve(config["private_origin"], mode)
            _m.verify_retention(home)
            supervisor_hash = _m.verify_supervisor(home, config)
            evidence_reader = _m.ReviewedGitHubEvidence if dynamic else _m.GitHubEvidence
            github = evidence_reader(
                _m.Path(config["gh"]),
                config["repository"],
                _m.Path(
                    source_transition["after"]["common"]
                    if source_transition
                    else (
                        source_repository["common"]
                        if source_repository
                        else config["source_common"]
                    )
                ),
            )
            if github.latest() != (executor_revision if mode in _m.TRIAL_MODES else target):
                raise _m.UpdateBlocked("resident_master_moved")
            proof = github.qualify(target)
            executor_proof = github.qualify(executor_revision) if mode in _m.TRIAL_MODES else proof
            if (
                (root / "quarantine.json").exists()
                and _m.read_json(root / "quarantine.json").get("sha") == target
                and retry is None
            ):
                raise _m.UpdateBlocked("resident_failed_candidate_requires_retry")
            primary, gateway = _m.Path(config["project"]), _m.read_json(server / "resident.json")
            _m.verify_rollback_mcp_disabled(mode, gateway)
            if mode in _m.ATTACHED_MCP_PRESERVATION_MODES:
                _m.verify_research_bot_execution(gateway)
            for project in (primary, _m.Path(gateway["project"])):
                _m.c.clean(project, previous)
            manifest = _m.read_json(home / "install/manifest.json")
            accepted = _m.read_json(root / "accepted.json")
            candidate_before = _m.read_json(root / "candidate.json")
            if (
                gateway["revision"] != previous
                or manifest.get("status") != "installed"
                or manifest.get("code_commit") != previous
                or accepted.get("target") != expected_acceptance
            ):
                raise _m.UpdateBlocked("model_upgrade_previous_changed")
            if expected_baseline is not None:
                if gateway.get("binding", {}).get("revision") != previous:
                    raise _m.UpdateBlocked("reviewed_upgrade_baseline_drift_changed")
                _m.verify_baseline_drift(
                    home, source, expected_baseline, previous, accepted, candidate_before
                )
            if mode == _m.ETF_WEEKLY_ADMISSION_V2_MODE:
                _m.weekly_primary_identity_precheck(home, previous)
            elif mode not in _m.TRIAL_MODES:
                _m.verify_primary(home, previous, mode)
            event_before = (
                _m.event_schedules_disabled(home) if mode in _m.EVENT_PRESERVATION_MODES else None
            )
            _m.g.no_private_processes(server)
            directory = root / "artifacts" / target
            _m.g.private_root(directory)
            artifact_source = directory / "source"
            if not artifact_source.exists():
                _m.c.git(source, "worktree", "add", "--detach", str(artifact_source), target)
            _m.c.clean(artifact_source, target)
            if mode in _m.TRIAL_MODES:
                reviewed = _m.review(artifact_source, target, mode)
            old_wheel = _m.build_release_wheel(primary, primary, directory / "old" / previous)
            new_wheel = _m.build_release_wheel(primary, artifact_source, directory / "new" / target)
            plist = _m.Path.home() / "Library/LaunchAgents" / (_m.g.LABEL + ".plist")
            pid = _m.g.job_pid()
            signature = _m.g.process(pid) if pid else None
            payload = _m.plistlib.loads(plist.read_bytes())
            python = str(primary / ".venv/bin/python")
            expected_argv = [
                python,
                "-m",
                "app.research_web.multiuser.resident",
                "--root",
                str(server),
            ]
            if (
                payload.get("ProgramArguments") != expected_argv
                or payload.get("WorkingDirectory") != gateway["project"]
                or payload.get("Label") != _m.g.LABEL
                or not signature
                or _m.g.listener_pids() != {pid}
                or _m.g.native_image(pid) != _m.g.native_image(_m.os.getpid())
            ):
                raise _m.UpdateBlocked("model_upgrade_gateway_identity_unknown")
            if _m.Path(_m.sys.prefix).resolve() != (primary / ".venv").resolve():
                raise _m.UpdateBlocked("model_upgrade_interpreter_unknown")
            _m.g.verify_signal_contract()
            _m.g.no_children(pid)
            state = {
                "version": 5 if mode == _m.TRIAL_SUCCESSOR_MODE else 4,
                "mode": mode,
                "previous": previous,
                "target": target,
                "source": str(artifact_source),
                "reviewed": reviewed,
                "proof": proof,
                "phase": "prepared",
                "transaction": str(_m.uuid4()),
                "config": config,
                "gateway_config": gateway,
                "gateway_command": signature.split(maxsplit=5)[-1],
                "gateway_plist": str(plist),
                "gateway_plist_sha256": _m.c.digest(plist),
                "primary_project": str(primary),
                "gateway_project": gateway["project"],
                "manifest": manifest,
                "model_before": _m.model_metadata(config),
                "accepted": accepted,
                "candidate_before": candidate_before,
                **({"baseline_drift": expected_baseline} if expected_baseline is not None else {}),
                **({"discard_fingpt_history": True} if discard_fingpt_history else {}),
                "new_wheel": new_wheel,
                "old_wheel": old_wheel,
                "controller_sha256": _m.c.digest(root / "controller.pyz"),
                "supervisor_plist_sha256": supervisor_hash,
            }
            if source_repository is not None:
                state["source_repository"] = source_repository
            if discard_fingpt_history:
                from app.research_web.multiuser.fingpt_config import FinGPTConfig

                workspace = FinGPTConfig.configured(server)
                if workspace is None or not workspace.cookie_isolated:
                    raise _m.UpdateBlocked("fingpt_workspace_configuration_required")
                state["fingpt_workspace_origin"] = workspace.origin
            if mode in _m.EVENT_PRESERVATION_MODES:
                state["event_schedules_before"] = event_before
                _m.verify_event_schedules(home, state)
            if mode in _m.BUSINESS_INDEX_MODES:
                state["asset_index_before"] = _m.asset_index_snapshot(home)
            for role in ("primary", "gateway"):
                project = _m.Path(state[role + "_project"])
                info = project.stat()
                state[role + "_identity"] = [info.st_dev, info.st_ino]
                state[role + "_repository"] = _m.repository_identity(project, config["repository"])
                _m.c.git(project, "cat-file", "-e", f"{target}^{{commit}}")
            if mode in _m.ATTACHED_MCP_PRESERVATION_MODES:
                state["research_bot_mcp_before"] = _m.Operations(
                    home, state, None, None, None
                ).research_bot_gateway_health(previous=True, fenced=False)
            if mode in _m.TRIAL_MODES:
                from . import trial_retirement as trial

                manifest_value = _m.read_json(trial_manifest)
                trial.authorize(home, manifest_value, trial_manifest_sha256)
                executor_path = (
                    source if mode == _m.TRIAL_SUCCESSOR_MODE else directory / "executor"
                )
                if mode != _m.TRIAL_SUCCESSOR_MODE and not executor_path.exists():
                    _m.c.git(
                        source, "worktree", "add", "--detach", str(executor_path), executor_revision
                    )
                _m.c.clean(executor_path, executor_revision)
                state.update(
                    executor_revision=executor_revision,
                    executor_proof=executor_proof,
                    executor_source=str(executor_path),
                    source_transition=source_transition,
                    trial_authorization=manifest_value,
                    trial_authorization_sha256=trial_manifest_sha256,
                    trial_backup_parent=str(trial_backup_parent),
                )
            if mode == _m.TRIAL_SUCCESSOR_MODE:
                from . import trial_successor as successor

                state = successor.stage(home, source, state, github)
                stage_ref = state["successor"]["stage"]
                state["successor"] = {
                    **retry,
                    "stage": stage_ref,
                    "authorization_sha256": trial_manifest_sha256,
                }
                successor.ensure_recovery_job(home, state)
            else:
                state["recovery"] = _m.install_recovery(
                    home,
                    _m.Path(state.get("executor_source", artifact_source)),
                    target,
                    python,
                    **({"executor_revision": executor_revision} if mode in _m.TRIAL_MODES else {}),
                )
            # Exercise the exact recovery identity contract before any fence
            # publication or stop; an apply-only proof cannot protect rollback.
            _m.validate_state(home, state, executor_source=source)
        from app.research_web.service_manager import WebServiceManager

        manager = WebServiceManager(
            project_root=_m.Path(state["primary_project"]),
            data_root=home / "research-web",
            python=str(_m.Path(state["primary_project"]) / ".venv/bin/python"),
            node=config["node"],
            web_port=config["web_port"],
            runtime_port=config["runtime_port"],
        )
        if state["mode"] in {_m.ETF_WEEKLY_ADMISSION_MODE, _m.ETF_WEEKLY_ADMISSION_V2_MODE}:
            try:
                _m.weekly_monitoring_bridge(
                    home, state, manager, weekly_monitoring_action, recovering=recovering
                )
            except Exception as error:
                _m.log.warning(
                    "weekly_monitoring_bridge_deferred error_type=%s", type(error).__name__
                )
                if (
                    isinstance(error, _m.UpdateBlocked)
                    and str(error) != "weekly_monitoring_native_unknown"
                ):
                    raise
                return {
                    "status": "recovery_required" if recovering else "deferred",
                    "reason": "weekly_monitoring_unverified",
                }
        if not recovering and state["mode"] == _m.ETF_WEEKLY_ADMISSION_V2_MODE:
            # Refresh completed with catalog locks released; the original full
            # verifier now proves Host and Native idle before any service fence.
            _m.verify_primary(home, previous, state["mode"])
            # The historical verifier uses truthiness for Native activity. V2
            # additionally requires a fresh explicit empty list and Host false;
            # neither an unknown falsey value nor a new Host activity is idle.
            observed = _m.weekly_primary_identity_precheck(home, previous)
            if observed.get("active") is not False:
                raise _m.MaintenanceBusy("research_active_or_unknown")
        # In the gateway-only crash window a local primary caller could have
        # started work before a durable primary journal existed. Do not create
        # that journal or reservations until this real activity check is idle.
        if not recovering and state["mode"] in _m.TRIAL_MODES:
            _m.Operations(home, state, manager, None, None).capture_trial_processes()
        terminal_pending = (
            recovering
            and state["mode"] in _m.TRIAL_MODES
            and state.get("trial_terminal_intent") is not None
        )
        successor_pending = (
            recovering
            and state["mode"] == _m.TRIAL_SUCCESSOR_MODE
            and state.get("successor", {}).get("observe_only") is True
        )
        if (
            not terminal_pending
            and not successor_pending
            and _m.Operations(home, state, manager, None, None).idle() is not True
        ):
            return {"status": "recovery_required" if recovering else "deferred"}
        recheck_previous = not _m.post_deploy_rollback(state) and (
            state["mode"] in _m.ATTACHED_MCP_PRESERVATION_MODES or _m.dynamic_release(state)
        )
        if not recovering:
            # Establish recovery ownership BEFORE BirthFence publishes any
            # durable slot. A crash in __enter__ must never orphan reservations.
            _m.Operations(home, state, manager, None, None).prepare_fence(state)
        elif state["phase"] == "preparing" and not recheck_previous:
            # No service/source effect is possible before checkpoint prepared.
            _m.validate_configuration(home, state)
            if state["mode"] not in _m.TRIAL_MODES:
                _m.verify_primary(
                    home,
                    state["target"] if _m.post_deploy_rollback(state) else previous,
                    state["mode"],
                )
            if not _m.post_deploy_rollback(state):
                _m.g.preserved(home, state["before"])
                _m.verify_asset_index(home, state)
            if state["mode"] in _m.EVENT_PRESERVATION_MODES:
                _m.verify_event_schedules(home, state)
            journal.unlink()
            _m.c.sync_directory(journal.parent)
            return {"status": "aborted_before_signal"}
        fence = stack.enter_context(
            _m.BirthFence(
                server,
                state["gateway_config"]["binding"]["primary_user_id"],
                resume=(server / "run/birth-fence.json").exists(),
                transaction=state["transaction"],
            )
        )
        lease = stack.enter_context(manager._installation_start_scope())
        ops = _m.Operations(home, state, manager, lease, fence)
        if recovering and state["phase"] == "preparing":
            # Abort only after the live previous state is verified under the
            # same account birth fence and installation scope as execution.
            _m.validate_configuration(home, state)
            ops.verify(previous=True)
            journal.unlink()
            _m.c.sync_directory(journal.parent)
            return {"status": "aborted_before_signal"}
        if (
            recovering
            and state["mode"] == _m.TRIAL_SUCCESSOR_MODE
            and not terminal_pending
            and state.get("successor", {}).get("origin") == "handoff"
            and state.get("successor", {}).get("observe_only") is True
        ):
            from . import trial_successor as successor

            fence.retain = True
            successor.accept(ops)
        if not recovering and rollback_target is None:
            latest_expected = executor_revision if mode in _m.TRIAL_MODES else target
            if github.latest() != latest_expected or github.qualify(target) != proof:
                raise _m.UpdateBlocked("resident_master_or_evidence_moved")
            if mode in _m.TRIAL_MODES and github.qualify(executor_revision) != executor_proof:
                raise _m.UpdateBlocked("resident_executor_evidence_moved")
            if recheck_previous:
                _m.validate_configuration(home, state)
                ops.verify(previous=True)
        return _m.execute(ops, state, recovering=recovering or rollback_target is not None)


def main(argv=None):
    _m = _facade()
    parser = _m.argparse.ArgumentParser(description=_m.__doc__)
    parser.add_argument(
        "command",
        choices=(
            "apply",
            "apply-reviewed",
            "apply-assets",
            "apply-assets-v2",
            "apply-assets-v3",
            "apply-assets-v4",
            "apply-assets-v5",
            "apply-assets-v6",
            "apply-assets-v7",
            "apply-assets-v8",
            "apply-assets-v9",
            "apply-market",
            "apply-market-gaps",
            "apply-market-history",
            "apply-market-terminal",
            "apply-market-preview",
            "apply-market-breadth",
            "apply-events",
            "apply-market-live",
            "apply-market-live-v2",
            "apply-market-daily",
            "apply-research-bot",
            "apply-research-bot-freshness",
            "apply-resident-storage-identity",
            "apply-strategy-validation",
            "apply-local-knowledge",
            "rollback-local-knowledge",
            "apply-navigation-ui",
            "apply-trial-retirement",
            "apply-trial-retirement-v2",
            "handoff-trial-retirement",
            "apply-etf-weekly",
            "apply-dossiers",
            "apply-discovery",
            "apply-fingpt",
            "rollback-fingpt",
            "apply-etf-weekly-v2",
            "apply-etf-historical",
            "apply-etf-weekly-admission",
            "apply-etf-weekly-admission-v2",
            "recover",
        ),
    )
    parser.add_argument("--home", type=_m.Path, default=_m.Path.home() / ".research-workbench")
    parser.add_argument("--source", type=_m.Path)
    parser.add_argument("--expected-previous")
    parser.add_argument("--expected-target")
    parser.add_argument("--expected-baseline")
    parser.add_argument("--discard-fingpt-history", action="store_true")
    parser.add_argument("--rollback-target")
    parser.add_argument("--end-weekly-waiting", action="store_true")
    parser.add_argument("--weekly-monitoring-action", type=_m.Path)
    parser.add_argument("--trial-manifest", type=_m.Path)
    parser.add_argument("--trial-manifest-sha256")
    parser.add_argument("--trial-backup-parent", type=_m.Path)
    parser.add_argument("--trial-terminal-receipt", type=_m.Path)
    parser.add_argument("--handoff-journal-sha256")
    parser.add_argument("--handoff-journal-dev", type=int)
    parser.add_argument("--handoff-journal-ino", type=int)
    args = parser.parse_args(argv)
    _m.logging.basicConfig(filename=args.home / "logs/model-upgrade.log", level=_m.logging.INFO)
    try:
        if args.expected_baseline is not None and args.command != "apply-reviewed":
            raise _m.UpdateBlocked("reviewed_upgrade_baseline_drift_forbidden")
        explicit_versions = args.expected_previous is not None or args.expected_target is not None
        if args.command == "apply-reviewed" or (
            args.command == "apply-fingpt" and explicit_versions
        ):
            if (
                args.source is None
                or not _m.g.SHA.fullmatch(args.expected_previous or "")
                or not _m.g.SHA.fullmatch(args.expected_target or "")
                or args.expected_previous == args.expected_target
            ):
                raise _m.UpdateBlocked("reviewed_upgrade_arguments_invalid")
        elif args.expected_previous is not None or args.expected_target is not None:
            raise _m.UpdateBlocked("reviewed_upgrade_arguments_forbidden")
        handoff_values = (
            args.handoff_journal_sha256,
            args.handoff_journal_dev,
            args.handoff_journal_ino,
        )
        if args.command == "handoff-trial-retirement":
            if args.trial_terminal_receipt is not None:
                raise _m.UpdateBlocked("trial_successor_flags_invalid")
            if (
                any(value is None for value in handoff_values)
                or args.trial_manifest is not None
                or args.trial_manifest_sha256 is not None
                or args.trial_backup_parent is not None
                or args.end_weekly_waiting
                or args.weekly_monitoring_action is not None
            ):
                raise _m.UpdateBlocked("trial_successor_flags_invalid")
            result = _m.handoff_trial(
                args.home,
                args.source,
                expected_sha256=args.handoff_journal_sha256,
                expected_identity=(args.handoff_journal_dev, args.handoff_journal_ino),
            )
            getattr(_m, "print", print)(_m.json.dumps(result))
            return 0 if result["status"] in {"deployed", "rolled_back"} else 2
        if any(value is not None for value in handoff_values):
            raise _m.UpdateBlocked("trial_successor_flags_forbidden")
        if (
            args.end_weekly_waiting or args.weekly_monitoring_action is not None
        ) and args.command not in {"apply-etf-weekly-admission", "apply-etf-weekly-admission-v2"}:
            raise _m.UpdateBlocked("weekly_monitoring_flags_forbidden")
        if args.command in {"apply-etf-weekly-admission", "apply-etf-weekly-admission-v2"} and (
            not args.end_weekly_waiting or args.weekly_monitoring_action is None
        ):
            raise _m.UpdateBlocked("weekly_monitoring_authorization_required")
        if args.command == "recover":
            _m.activate_recovery_source(args.home)
        rollback_command = args.command in {"rollback-fingpt", "rollback-local-knowledge"}
        if rollback_command != (args.rollback_target is not None) or (
            rollback_command
            and (args.source is not None or not _m.g.SHA.fullmatch(args.rollback_target or ""))
        ):
            prefix = "local_knowledge" if args.command == "rollback-local-knowledge" else "fingpt"
            raise _m.UpdateBlocked(f"{prefix}_rollback_arguments_invalid")
        result = _m.operate(
            args.home,
            args.source,
            recovering=args.command == "recover",
            **(
                {
                    "expected_previous": args.expected_previous,
                    "expected_target": args.expected_target,
                }
                if args.command in {"apply-reviewed", "apply-fingpt"} and explicit_versions
                else {}
            ),
            **(
                {"expected_baseline": args.expected_baseline}
                if args.expected_baseline is not None
                else {}
            ),
            **({"rollback_target": args.rollback_target} if args.rollback_target else {}),
            **({"discard_fingpt_history": True} if args.discard_fingpt_history else {}),
            mode={
                "apply-reviewed": _m.REVIEWED_MODE,
                "apply-assets": _m.ASSET_MODE,
                "apply-assets-v2": _m.ASSET_V2_MODE,
                "apply-assets-v3": _m.ASSET_V3_MODE,
                "apply-assets-v4": _m.ASSET_V4_MODE,
                "apply-assets-v5": _m.ASSET_V5_MODE,
                "apply-assets-v6": _m.ASSET_V6_MODE,
                "apply-assets-v7": _m.ASSET_V7_MODE,
                "apply-assets-v8": _m.ASSET_V8_MODE,
                "apply-assets-v9": _m.ASSET_V9_MODE,
                "apply-market": _m.MARKET_MODE,
                "apply-market-gaps": _m.MARKET_GAPS_MODE,
                "apply-market-history": _m.MARKET_HISTORY_MODE,
                "apply-market-terminal": _m.MARKET_TERMINAL_MODE,
                "apply-market-preview": _m.MARKET_PREVIEW_MODE,
                "apply-market-breadth": _m.MARKET_BREADTH_MODE,
                "apply-events": _m.EVENT_MODE,
                "apply-market-live": _m.MARKET_LIVE_MODE,
                "apply-market-live-v2": _m.MARKET_LIVE_V2_MODE,
                "apply-market-daily": _m.MARKET_DAILY_MODE,
                "apply-research-bot": _m.RESEARCH_BOT_MODE,
                "apply-research-bot-freshness": _m.RESEARCH_BOT_V2_MODE,
                "apply-resident-storage-identity": _m.STORAGE_IDENTITY_MODE,
                "apply-strategy-validation": _m.STRATEGY_VALIDATION_MODE,
                "apply-local-knowledge": _m.LOCAL_KNOWLEDGE_MODE,
                "rollback-local-knowledge": _m.LOCAL_KNOWLEDGE_MODE,
                "apply-navigation-ui": _m.UNIFIED_NAVIGATION_MODE,
                "apply-trial-retirement": _m.TRIAL_MODE,
                "apply-trial-retirement-v2": _m.TRIAL_SUCCESSOR_MODE,
                "apply-etf-weekly": _m.ETF_WEEKLY_MODE,
                "apply-dossiers": _m.DOSSIERS_MODE,
                "apply-discovery": _m.DISCOVERY_MODE,
                "apply-fingpt": _m.FINGPT_MODE,
                "rollback-fingpt": _m.FINGPT_MODE,
                "apply-etf-weekly-v2": _m.ETF_WEEKLY_V2_MODE,
                "apply-etf-historical": _m.ETF_HISTORICAL_MODE,
                "apply-etf-weekly-admission": _m.ETF_WEEKLY_ADMISSION_MODE,
                "apply-etf-weekly-admission-v2": _m.ETF_WEEKLY_ADMISSION_V2_MODE,
            }.get(args.command, _m.MODE),
            **(
                {"trial_terminal_receipt": args.trial_terminal_receipt}
                if args.trial_terminal_receipt is not None
                else {}
            ),
            **(
                {
                    "trial_manifest": args.trial_manifest,
                    "trial_manifest_sha256": args.trial_manifest_sha256,
                    "trial_backup_parent": args.trial_backup_parent,
                }
                if any(
                    v is not None
                    for v in (
                        args.trial_manifest,
                        args.trial_manifest_sha256,
                        args.trial_backup_parent,
                    )
                )
                else {}
            ),
            **(
                {
                    "end_weekly_waiting": True,
                    "weekly_monitoring_action": args.weekly_monitoring_action,
                }
                if args.command in {"apply-etf-weekly-admission", "apply-etf-weekly-admission-v2"}
                else {}
            ),
        )
        getattr(_m, "print", print)(_m.json.dumps(result))
        if rollback_command:
            return 0 if result["status"] == "rolled_back" else 2
        return 0 if result["status"] in {"deployed", "not_required"} else 2
    except _m.MaintenanceBusy:
        getattr(_m, "print", print)(
            _m.json.dumps({"status": "deferred", "reason": "research_or_maintenance_busy"})
        )
        return 2
    except Exception as error:
        _m.log.exception("model_upgrade_blocked")
        getattr(_m, "print", print)(
            _m.json.dumps(
                {
                    "status": "blocked",
                    "reason": (
                        str(error) if isinstance(error, _m.UpdateBlocked) else type(error).__name__
                    ),
                }
            )
        )
        return 1
