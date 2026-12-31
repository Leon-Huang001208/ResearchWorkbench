"""Host probes, recovery artifact management, state/config validation, and wheel builds."""

from __future__ import annotations

import sys
from pathlib import Path


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def request_json(url):
    _m = _facade()
    with _m.urllib.request.build_opener(_m.urllib.request.ProxyHandler({})).open(
        url, timeout=15
    ) as r:
        return _m.json.load(r)


def ports_are_free(ports):
    _m = _facade()
    for port in ports:
        with _m.socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                return False
    return True


def model_metadata(config):
    _m = _facade()
    value = _m.request_json(f"http://127.0.0.1:{config['web_port']}/api/research/runtime")
    if (
        value.get("connected") is not True
        or value.get("health_check_passed") is not True
        or (
            type(value.get("credential_configured")) is not bool
            and value.get("credential_storage") != "not_required"
        )
    ):
        raise _m.MaintenanceBusy("model_upgrade_credential_state_unknown")
    return {
        key: value.get(key)
        for key in ("provider", "model", "credential_configured", "credential_storage")
    }


def verify_retention(home):
    _m = _facade()
    index = _m.read_business_index(home / "research-web/index.json")
    sessions = index.get("sessions")
    if not isinstance(sessions, dict):
        raise _m.UpdateBlocked("model_upgrade_session_state_unknown")
    cutoff = _m.time.time() - 30 * 86400 + 3600
    if any(
        not isinstance(row, dict)
        or (isinstance(row.get("deleted_at"), (int, float)) and row["deleted_at"] <= cutoff)
        for row in sessions.values()
    ):
        raise _m.UpdateBlocked("model_upgrade_retention_due")


def verify_fingpt_rollback_retention(home):
    _m = _facade()
    _m.verify_retention(home)
    for folder in (home / "server/users").iterdir():
        if (folder / "research-web/index.json").is_file():
            _m.verify_retention(folder)


def verify_serve(origin, mode=None):
    _m = _facade()
    from urllib.parse import urlsplit

    value = _m.json.loads(_m.g.run([_m.TAILSCALE, "serve", "status", "--json"]))
    host = urlsplit(origin).netloc
    authority = host + ":443"
    web = value.get("Web", {})
    handlers = web.get(authority, {}).get("Handlers", {})
    extra_web, extra_tcp = {}, {}
    if mode == _m.LOCAL_KNOWLEDGE_MODE or (
        mode in {_m.REVIEWED_MODE, _m.FINGPT_MODE}
        and (host + ":9443" in web or "9443" in value.get("TCP", {}))
    ):
        extra_web[host + ":9443"] = {"Handlers": {"/": {"Proxy": "http://127.0.0.1:18181"}}}
        extra_tcp["9443"] = {"HTTPS": True}
    if mode in {_m.LOCAL_KNOWLEDGE_MODE, _m.REVIEWED_MODE, _m.FINGPT_MODE} and (
        host + ":8443" in web or "8443" in value.get("TCP", {})
    ):
        authority_8443 = host + ":8443"
        t3_route = {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3773"}}}
        # RWB shares Serve with independently managed services on this host.
        extra_web[authority_8443] = (
            t3_route
            if mode == _m.REVIEWED_MODE and web.get(authority_8443) == t3_route
            else {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8097"}}}
        )
        extra_tcp["8443"] = {"HTTPS": True}
    # Existing /collections is a separate private service and is never changed.
    if (
        value.get("AllowFunnel")
        or set(web) != {authority, *extra_web}
        or set(handlers) - {"/", "/collections"}
        or handlers.get("/") != {"Proxy": "http://127.0.0.1:8089"}
        or any(web.get(key) != expected for key, expected in extra_web.items())
        or value.get("TCP") != {"443": {"HTTPS": True}, **extra_tcp}
        or (
            mode in {_m.LOCAL_KNOWLEDGE_MODE, _m.REVIEWED_MODE, _m.FINGPT_MODE}
            and any(route.get("HTTPS") is not True for route in value["TCP"].values())
        )
    ):
        raise _m.UpdateBlocked("model_upgrade_private_route_unknown")


def verify_private_fence(origin):
    """No redirect or primary HTML may make the old controller clear its journal."""

    _m = _facade()

    class NoRedirect(_m.urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_args, **_kwargs):
            return None

    opener = _m.urllib.request.build_opener(_m.urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(origin + "/", timeout=15):
            pass
    except _m.urllib.error.HTTPError as error:
        if error.code == 503:
            return
    raise _m.UpdateBlocked("model_upgrade_private_fence_unverified")


def reserved_owners(server, transaction):
    """Validate only this fence's directory reservations; never mistake one for work."""
    _m = _facade()
    owners = set((server / "users").glob("*/state/owner.json"))
    journal = server / "run/birth-fence.json"
    if not journal.exists():
        return not owners
    value = _m.read_json(journal)
    if value.get("version") != 1 or value.get("transaction") != transaction:
        return False
    expected = set()
    for slot in value["slots"]:
        user = slot["user"]
        if str(_m.UUID(user)) != user:
            return False
        p = server / "users" / user / "state/owner.json"
        info = p.lstat()
        marker = p / "reservation"
        token_info = marker.lstat()
        if (
            p.resolve() != p
            or not _m.stat.S_ISDIR(info.st_mode)
            or info.st_uid != _m.os.getuid()
            or info.st_mode & 0o077
            or [info.st_dev, info.st_ino] != slot["identity"]
            or sorted(x.name for x in p.iterdir()) != ["reservation"]
            or not _m.stat.S_ISREG(token_info.st_mode)
            or token_info.st_uid != _m.os.getuid()
            or token_info.st_mode & 0o077
            or token_info.st_nlink != 1
            or token_info.st_size != len(transaction)
            or marker.is_symlink()
            or marker.read_text() != transaction
        ):
            return False
        expected.add(p)
    return owners == expected


def validate_executor(source, target, state=None):
    _m = _facade()
    actual = _m.Path(_m.__file__)
    if state is not None and ".pyz/" in str(actual):
        artifact = _m.Path(state["recovery"]["artifact"])
        if (
            _m.Path(_m.sys.argv[0]).absolute() != artifact
            or str(actual) != str(artifact) + "/resident/model_provider_upgrade.py"
            or _m.c.digest(artifact) != state["recovery"]["sha256"]
        ):
            raise _m.UpdateBlocked("other_model_recovery_version")
    elif actual.resolve() != source / _m.MODULE or actual.read_bytes() != _m.g.git_bytes(
        source, target, _m.Path(_m.MODULE).name
    ):
        raise _m.UpdateBlocked("model_upgrade_executor_unverified")


def verify_supervisor(home, config):
    """The known immutable recovery peer must remain installed and scheduled."""
    _m = _facade()
    plist = _m.Path.home() / "Library/LaunchAgents" / (_m.c.LABEL + ".plist")
    payload = _m.plistlib.loads(plist.read_bytes())
    expected = [
        config["python"],
        str(home / "resident/controller.pyz"),
        "tick",
        "--home",
        str(home),
    ]
    if (
        payload.get("ProgramArguments") != expected
        or payload.get("Label") != _m.c.LABEL
        or payload.get("WorkingDirectory") != str(home)
        or payload.get("StartInterval") != 60
        or payload.get("RunAtLoad") is not True
    ):
        raise _m.UpdateBlocked("model_upgrade_supervisor_unknown")
    loaded = _m.g.run(["/bin/launchctl", "print", f"gui/{_m.os.getuid()}/{_m.c.LABEL}"])
    if str(plist) not in loaded or str(home / "resident/controller.pyz") not in loaded:
        raise _m.UpdateBlocked("model_upgrade_supervisor_unknown")
    return _m.c.digest(plist)


def private_artifact(path):
    _m = _facade()
    info = path.lstat()
    if (
        path.resolve() != path
        or not _m.stat.S_ISREG(info.st_mode)
        or info.st_uid != _m.os.getuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
    ):
        raise _m.UpdateBlocked("model_upgrade_artifact_unsafe")


def activate_recovery_source(home: Path) -> None:
    """Bind app dependencies to the preserved Git source, never the replaced wheel."""
    _m = _facade()
    if ".pyz/" not in str(_m.__file__):
        return
    journal = home / "server/run/gateway-upgrade.json"
    if not journal.exists() and not journal.is_symlink():
        return
    try:
        state = _m.g.read_upgrade_journal(journal)
        artifact = _m.Path(_m.sys.argv[0]).absolute()
        _m.private_artifact(artifact)
        if state.get("mode") == _m.TRIAL_SUCCESSOR_MODE:
            from . import trial_successor as successor

            if str(artifact) != state["recovery"]["artifact"]:
                raise _m.UpdateBlocked("trial_successor_executor_changed")
            successor.verify_handoff(home, state)
            product_source = home / "resident/artifacts" / _m.TRIAL_PAYLOAD / "source"
            if str(product_source) != state["source"] or product_source.resolve() != product_source:
                raise _m.UpdateBlocked("trial_successor_product_source_changed")
            _m.c.clean(product_source, _m.TRIAL_PAYLOAD)
            _m.sys.path.insert(0, str(product_source))
            return
        if (
            state.get("version") != 4
            or state.get("mode")
            not in {_m.MODE, _m.REVIEWED_MODE, *_m.TRIAL_MODES, *_m.ASSET_MODES}
            or str(artifact) != state["recovery"]["artifact"]
            or _m.c.digest(artifact) != state["recovery"]["sha256"]
            or not _m.re.fullmatch(r"[a-f0-9]{40}", state["target"])
        ):
            raise ValueError("recovery identity")
        with _m.zipfile.ZipFile(artifact) as archive:
            if archive.getinfo("manifest.json").file_size > 65536:
                raise ValueError("manifest budget")
            manifest = _m.json.loads(archive.read("manifest.json"))
        source = _m.Path(state.get("executor_source", state["source"]))
        expected_source = (
            home
            / "resident/artifacts"
            / state["target"]
            / ("executor" if state.get("mode") in _m.TRIAL_MODES else "source")
        )
        if (
            source != expected_source
            or _m.Path(state["source"]) != home / "resident/artifacts" / state["target"] / "source"
            or not isinstance(manifest, dict)
            or set(manifest)
            != (
                {"target", "modules", "source", "executor_revision"}
                if state.get("mode") in _m.TRIAL_MODES
                else {"target", "modules", "source"}
            )
            or manifest.get("target") != state["target"]
            or manifest.get("source") != str(source)
            or manifest.get("executor_revision", state["target"])
            != state.get("executor_revision", state["target"])
            or source.resolve(strict=True) != source
            or source.stat().st_uid != _m.os.getuid()
        ):
            raise ValueError("source identity")
        _m.c.clean(source, state.get("executor_revision", state["target"]))
        # Parent-only import path: child services must still load their installed wheel.
        product_source = _m.Path(state["source"])
        _m.c.clean(product_source, state["target"])
        _m.sys.path.insert(0, str(product_source))
        _m.log.info("model_recovery_source_verified target=%s", state["target"])
    except Exception as error:
        _m.log.error("model_recovery_source_unavailable error_type=%s", type(error).__name__)
        raise _m.UpdateBlocked("model_upgrade_recovery_source_unavailable") from error


def install_recovery(
    home,
    source,
    target,
    python,
    *,
    executor_revision=None,
    executor_version=None,
    product_source=None,
    activate=True,
):
    """Freeze all operator modules from Git, before either journal or service mutation."""
    _m = _facade()
    _m.g.run(["/usr/bin/env", "PATH=" + _m.g.RECOVERY_PATH, "/usr/bin/git", "lfs", "version"])
    revision = executor_revision or target
    modules = _m.g.module_blobs(source, revision)
    buffer = _m.io.BytesIO()
    with _m.zipfile.ZipFile(buffer, "w", _m.zipfile.ZIP_DEFLATED) as z:
        for name in sorted(modules):
            z.writestr("resident/" + name, _m.g.git_bytes(source, revision, name))
        z.writestr("__main__.py", _m.ENTRY)
        z.writestr(
            "manifest.json",
            _m.json.dumps(
                (
                    {
                        "target": target,
                        "modules": modules,
                        "product_source": str(product_source),
                        "executor_revision": executor_revision,
                        "executor_version": executor_version,
                    }
                    if executor_version is not None
                    else {
                        "target": target,
                        "modules": modules,
                        "source": str(source),
                        **({"executor_revision": executor_revision} if executor_revision else {}),
                    }
                ),
                sort_keys=True,
            ),
        )
    raw = buffer.getvalue()
    checksum = _m.hashlib.sha256(raw).hexdigest()
    label = "com.research-workbench.model-recovery." + checksum[:16]
    artifact = home / "server/run" / (label + ".pyz")
    if artifact.exists():
        _m.private_artifact(artifact)
        if _m.c.digest(artifact) != checksum:
            raise _m.UpdateBlocked("model_upgrade_artifact_changed")
    else:
        with _m.os.fdopen(
            _m.os.open(
                artifact, _m.os.O_WRONLY | _m.os.O_CREAT | _m.os.O_EXCL | _m.os.O_NOFOLLOW, 0o600
            ),
            "wb",
        ) as f:
            f.write(raw)
            f.flush()
            _m.os.fsync(f.fileno())
    plist = _m.Path.home() / "Library/LaunchAgents" / (label + ".plist")
    payload = {
        "Label": label,
        "ProgramArguments": [python, str(artifact), "recover", "--home", str(home)],
        "RunAtLoad": True,
        "StartInterval": 30,
        "WorkingDirectory": str(home),
        "StandardOutPath": str(home / "logs/model-recovery.log"),
        "StandardErrorPath": str(home / "logs/model-recovery-error.log"),
        "EnvironmentVariables": {"PATH": _m.g.RECOVERY_PATH, "PYTHONDONTWRITEBYTECODE": "1"},
    }
    raw_plist = _m.plistlib.dumps(payload)
    if plist.exists():
        _m.private_artifact(plist)
        if plist.is_symlink() or plist.read_bytes() != raw_plist:
            raise _m.UpdateBlocked("model_upgrade_recovery_job_changed")
    else:
        with _m.os.fdopen(
            _m.os.open(
                plist, _m.os.O_WRONLY | _m.os.O_CREAT | _m.os.O_EXCL | _m.os.O_NOFOLLOW, 0o600
            ),
            "wb",
        ) as f:
            f.write(raw_plist)
            f.flush()
            _m.os.fsync(f.fileno())
    _m.c.sync_directory(plist.parent)
    _m.c.sync_directory(artifact.parent)
    if activate:
        try:
            _m.g.run(["/bin/launchctl", "bootstrap", f"gui/{_m.os.getuid()}", str(plist)])
        except _m.UpdateBlocked:
            loaded = _m.g.run(["/bin/launchctl", "print", f"gui/{_m.os.getuid()}/{label}"])
            if str(artifact) not in loaded or python not in loaded:
                raise _m.UpdateBlocked("model_upgrade_recovery_job_unknown") from None
    return {
        "artifact": str(artifact),
        "sha256": checksum,
        "plist": str(plist),
        "plist_sha256": _m.c.digest(plist),
        "modules": modules,
    }


def verify_baseline_drift(home, source, baseline, previous, accepted, candidate):
    """Bind the older acceptance to its existing wheel and the live release ancestry."""
    _m = _facade()
    if (
        not isinstance(baseline, str)
        or not _m.g.SHA.fullmatch(baseline)
        or baseline == previous
        or accepted.get("target") != baseline
        or candidate != accepted
    ):
        raise _m.UpdateBlocked("reviewed_upgrade_baseline_drift_changed")
    wheel = accepted.get("new_wheel", {})
    artifact_root = home / "resident/artifacts" / baseline
    path = _m.Path(wheel.get("path", ""))
    if (
        not path.is_relative_to(artifact_root)
        or path.resolve() != path
        or not path.is_file()
        or _m.c.digest(path) != wheel.get("sha256")
    ):
        raise _m.UpdateBlocked("reviewed_upgrade_baseline_wheel_changed")
    _m.c.git(source, "merge-base", "--is-ancestor", baseline, previous)
    for name in ("requirements/web.lock", "runtimes/research_web.json"):
        if _m.c.git(source, "rev-parse", f"{baseline}:{name}") != _m.c.git(
            source, "rev-parse", f"{previous}:{name}"
        ):
            raise _m.UpdateBlocked("reviewed_upgrade_dependencies_changed")


def validate_state(home, state, *, executor_source=None):
    _m = _facade()
    if str(_m.UUID(state.get("transaction", ""))) != state.get("transaction"):
        raise _m.UpdateBlocked("model_upgrade_journal_invalid")
    metadata = state.get("model_before")
    if not isinstance(metadata, dict) or set(metadata) != {
        "provider",
        "model",
        "credential_configured",
        "credential_storage",
    }:
        raise _m.UpdateBlocked("model_upgrade_journal_invalid")
    if (
        state.get("version") != (5 if state.get("mode") == _m.TRIAL_SUCCESSOR_MODE else 4)
        or state.get("mode") not in {_m.MODE, _m.REVIEWED_MODE, *_m.TRIAL_MODES, *_m.ASSET_MODES}
        or state.get("previous")
        != _m.previous_for(
            state["mode"], state.get("previous") if _m.dynamic_release(state) else None
        )
    ):
        raise _m.UpdateBlocked("model_upgrade_journal_invalid")
    acceptance = state.get("baseline_drift", state["previous"])
    if _m.dynamic_release(state) and (
        state["previous"] != state.get("manifest", {}).get("code_commit")
        or acceptance != state.get("accepted", {}).get("target")
        or acceptance != state.get("config", {}).get("baseline")
    ):
        raise _m.UpdateBlocked("reviewed_upgrade_previous_changed")
    if "baseline_drift" in state and state["mode"] != _m.REVIEWED_MODE:
        raise _m.UpdateBlocked("reviewed_upgrade_baseline_drift_forbidden")
    if not _m.g.SHA.fullmatch(state.get("target", "")) or state.get("phase") not in (
        "prepared",
        "preparing",
        *_m.FORWARD,
        *_m.BACKWARD,
    ):
        raise _m.UpdateBlocked("model_upgrade_journal_invalid")
    if "fingpt_post_deploy_rollback" in state and (
        state["fingpt_post_deploy_rollback"] is not True
        or state["mode"] != _m.FINGPT_MODE
        or state["phase"] not in ("preparing", *_m.BACKWARD)
    ):
        raise _m.UpdateBlocked("model_upgrade_journal_invalid")
    if "local_knowledge_post_deploy_rollback" in state and (
        state["local_knowledge_post_deploy_rollback"] is not True
        or state["mode"] != _m.LOCAL_KNOWLEDGE_MODE
        or state["phase"] not in ("preparing", *_m.BACKWARD)
    ):
        raise _m.UpdateBlocked("model_upgrade_journal_invalid")
    _m.validate_asset_snapshot(state)
    _m.verify_rollback_mcp_disabled(state.get("mode"), state.get("gateway_config"))
    if state.get("mode") in _m.EVENT_PRESERVATION_MODES:
        _m.verify_event_schedules(home, state)
    if state.get("mode") in _m.ATTACHED_MCP_PRESERVATION_MODES:
        observed = state.get("research_bot_mcp_before")
        if (
            type(observed) is not bool
            or state["gateway_config"].get("mcp_readonly_enabled", observed) is not observed
        ):
            raise _m.UpdateBlocked("research_bot_upgrade_mcp_observation_invalid")
    source = _m.Path(state["source"])
    if (
        state.get("mode") == _m.TRIAL_SUCCESSOR_MODE
        and executor_source is None
        and ".pyz/" not in str(_m.__file__)
    ):
        from . import trial_successor as successor

        successor.verify_handoff(home, state)
        # A source caller is accepted only from the exact reviewed stage revision.
        actual_source = _m.Path(_m.__file__).parents[2]
        _m.validate_executor(actual_source, state["executor_revision"], state)
    else:
        _m.validate_executor(
            (
                executor_source
                if executor_source is not None
                else _m.Path(state.get("executor_source", source))
            ),
            state.get("executor_revision", state["target"]),
            state,
        )
    expected = home / "resident/artifacts" / state["target"] / "source"
    if (
        source != expected
        or source.resolve() != source
        or (
            _m.review(source, state["target"], state["mode"], state["previous"])
            if _m.dynamic_release(state)
            else _m.review(source, state["target"], state["mode"])
        )
        != state["reviewed"]
    ):
        raise _m.UpdateBlocked("model_upgrade_source_changed")
    if _m.dynamic_release(state) and _m.repository_identity(
        source, state["config"]["repository"]
    ) != state.get("source_repository"):
        raise _m.UpdateBlocked("model_upgrade_source_changed")
    if "baseline_drift" in state:
        _m.verify_baseline_drift(
            home,
            source,
            acceptance,
            state["previous"],
            state["accepted"],
            state["candidate_before"],
        )
    if _m.c.git(source, "rev-parse", "--path-format=absolute", "--git-common-dir") != (
        _m.validate_trial_rebind(state)["source_common"]
        if state.get("mode") in _m.TRIAL_MODES
        else (
            state["source_repository"]["common"]
            if _m.dynamic_release(state)
            else state["config"]["source_common"]
        )
    ):
        raise _m.UpdateBlocked("model_upgrade_source_changed")
    if (
        state["controller_sha256"] != _m.CONTROLLER_SHA256
        or _m.c.digest(home / "resident/controller.pyz") != _m.CONTROLLER_SHA256
    ):
        raise _m.UpdateBlocked("model_upgrade_controller_changed")
    if state.get("mode") == _m.TRIAL_SUCCESSOR_MODE:
        from . import trial_successor as successor

        successor.verify_handoff(home, state)
        successor.verify_supervisor_boundary(home, state)
    elif _m.verify_supervisor(home, state["config"]) != state["supervisor_plist_sha256"]:
        raise _m.UpdateBlocked("model_upgrade_supervisor_changed")
    recovery = state["recovery"]
    artifact = _m.Path(recovery["artifact"])
    _m.private_artifact(artifact)
    if artifact.parent != home / "server/run" or _m.c.digest(artifact) != recovery["sha256"]:
        raise _m.UpdateBlocked("model_upgrade_artifact_changed")
    module_source = _m.Path(state.get("executor_source", source))
    module_revision = state.get("executor_revision", state["target"])
    if state.get("mode") == _m.TRIAL_MODE:
        _m.c.clean(module_source, module_revision)
        if (
            module_source != home / "resident/artifacts" / state["target"] / "executor"
            or _m.c.git(module_source, "rev-parse", "--path-format=absolute", "--git-common-dir")
            != _m.validate_trial_rebind(state)["source_common"]
        ):
            raise _m.UpdateBlocked("trial_retirement_executor_changed")
        if not _m.g.SHA.fullmatch(module_revision):
            raise _m.UpdateBlocked("trial_retirement_executor_changed")
    if state.get("mode") != _m.TRIAL_SUCCESSOR_MODE:
        with _m.zipfile.ZipFile(artifact) as z:
            manifest = _m.json.loads(z.read("manifest.json"))
            expected_manifest = {"target": state["target"], "modules": recovery["modules"]}
            if "source" in manifest or state["mode"] in {
                _m.EVENT_MODE,
                _m.MARKET_LIVE_MODE,
                _m.MARKET_LIVE_V2_MODE,
                _m.MARKET_DAILY_MODE,
                *_m.ATTACHED_MCP_PRESERVATION_MODES,
                _m.UNIFIED_NAVIGATION_MODE,
                _m.DOSSIERS_MODE,
                _m.DISCOVERY_MODE,
                _m.ETF_WEEKLY_V2_MODE,
                _m.ETF_HISTORICAL_MODE,
                _m.ETF_WEEKLY_ADMISSION_MODE,
                _m.ETF_WEEKLY_ADMISSION_V2_MODE,
            }:
                expected_manifest["source"] = str(module_source)
            if state.get("mode") in _m.TRIAL_MODES:
                expected_manifest["executor_revision"] = module_revision
            if manifest != expected_manifest or z.read("__main__.py").decode() != _m.ENTRY:
                raise _m.UpdateBlocked("model_upgrade_artifact_changed")
            if recovery["modules"] != _m.g.module_blobs(module_source, module_revision):
                raise _m.UpdateBlocked("model_upgrade_artifact_changed")
            for name in recovery["modules"]:
                if z.read("resident/" + name) != _m.g.git_bytes(
                    module_source, module_revision, name
                ):
                    raise _m.UpdateBlocked("model_upgrade_artifact_changed")
    if _m.c.digest(_m.Path(recovery["plist"])) != recovery["plist_sha256"]:
        raise _m.UpdateBlocked("model_upgrade_recovery_job_changed")
    for key in ("new_wheel", "old_wheel"):
        wheel = state[key]
        p = _m.Path(wheel["path"])
        if not p.is_relative_to(home / "resident/artifacts") or _m.c.digest(p) != wheel["sha256"]:
            raise _m.UpdateBlocked("model_upgrade_wheel_changed")
    for role in ("primary", "gateway"):
        p = _m.Path(state[role + "_project"])
        expected_project = (
            state["config"]["project"] if role == "primary" else state["gateway_config"]["project"]
        )
        if str(p) != expected_project:
            raise _m.UpdateBlocked("model_upgrade_project_changed")
        if p.resolve() != p or [p.stat().st_dev, p.stat().st_ino] != state[role + "_identity"]:
            raise _m.UpdateBlocked("model_upgrade_project_changed")
        _m.verify_release_repository(state, role)
        actual = _m.c.git(p, "rev-parse", "HEAD")
        if actual not in (_m.previous_for(state["mode"], state.get("previous")), state["target"]):
            raise _m.UpdateBlocked("model_upgrade_revision_unknown")
        _m.c.clean(p, actual)
    if _m.c.digest(_m.Path(state["gateway_plist"])) != state["gateway_plist_sha256"]:
        raise _m.UpdateBlocked("model_upgrade_job_changed")
    if state.get("mode") in _m.TRIAL_MODES and "trial_retirement" in state:
        from . import trial_retirement as trial

        trial.validate_record(state["trial_retirement"])
    _m.validate_configuration(home, state)


def repository_identity(project, repository):
    """Release clones need not share the development checkout's Git directory."""
    _m = _facade()
    common = _m.Path(_m.c.git(project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    info = common.lstat()
    if (
        common.resolve() != common
        or not _m.stat.S_ISDIR(info.st_mode)
        or info.st_uid != _m.os.getuid()
    ):
        raise _m.UpdateBlocked("model_upgrade_repository_unknown")
    origin = _m.c.git(project, "remote", "get-url", "origin")
    if origin not in {
        f"git@github.com:{repository}.git",
        f"https://github.com/{repository}.git",
        f"https://github.com/{repository}",
    }:
        raise _m.UpdateBlocked("model_upgrade_repository_unknown")
    after = common.lstat()
    if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
        raise _m.UpdateBlocked("model_upgrade_repository_changed")
    return {"common": str(common), "identity": [info.st_dev, info.st_ino]}


def verify_release_repository(state, role):
    _m = _facade()
    if (
        _m.repository_identity(_m.Path(state[role + "_project"]), state["config"]["repository"])
        != state[role + "_repository"]
    ):
        raise _m.UpdateBlocked("model_upgrade_repository_changed")


def verify_rollback_mcp_disabled(mode, gateway):
    """The sealed 5ff/a76 rollback profiles expose MCP state; absence is not off."""
    _m = _facade()
    if mode in _m.MCP_DISABLED_ROLLBACK_MODES and (
        not isinstance(gateway, dict) or gateway.get("mcp_readonly_enabled") is not False
    ):
        _m.log.warning("resident_upgrade_old_mcp_not_disabled profile=%s", mode)
        raise _m.UpdateBlocked(
            "navigation_upgrade_mcp_config_not_disabled"
            if mode == _m.UNIFIED_NAVIGATION_MODE
            else "market_live_upgrade_mcp_config_not_disabled"
        )


def verify_research_bot_execution(gateway):
    """Reject a configured service-only transition before starting this fixed profile."""
    _m = _facade()
    from app.research_web.mcp_facade.config import resident_execution

    try:
        service_only, oauth_origin = resident_execution(
            gateway, mcp_enabled=gateway.get("mcp_readonly_enabled") is True
        )
    except ValueError as exc:
        _m.log.warning("research_bot_upgrade_gateway_execution_invalid", extra={"code": str(exc)})
        raise _m.UpdateBlocked("research_bot_upgrade_gateway_execution_invalid") from exc
    if service_only or oauth_origin is not None:
        raise _m.UpdateBlocked("research_bot_upgrade_gateway_not_embedded")


def gateway_configuration(state, previous=False):
    _m = _facade()
    old = state["gateway_config"]
    if previous:
        return old
    return {
        **old,
        "revision": state["target"],
        "binding": {**old["binding"], "revision": state["target"]},
        **(
            {"mcp_readonly_enabled": False}
            if state.get("mode") in _m.EVENT_PRESERVATION_MODES
            else {}
        ),
        **({"alphadesk_qa": True} if state.get("mode") == _m.FINGPT_MODE else {}),
        **(
            {
                "weknora_oauth_origin": state["fingpt_workspace_origin"],
                "weknora_cookie_isolated": True,
            }
            if state.get("discard_fingpt_history") and state.get("fingpt_workspace_origin")
            else {}
        ),
        **(
            {"weknora_origin": _m.LOCAL_KNOWLEDGE_ORIGIN}
            if state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE
            else {}
        ),
    }


def gateway_configuration_matches(state, actual, previous):
    _m = _facade()
    expected = _m.gateway_configuration(state, previous)
    if state.get("mode") not in {
        *_m.EVENT_PRESERVATION_MODES,
        *_m.ATTACHED_MCP_PRESERVATION_MODES,
        _m.FINGPT_MODE,
        _m.REVIEWED_MODE,
    }:
        return actual == expected
    # JSON equality preserves boolean/number distinctions and missing fields.
    return _m.json.dumps(actual, sort_keys=True, allow_nan=False) == _m.json.dumps(
        expected, sort_keys=True, allow_nan=False
    )


def read_event_gateway_health(config):
    """Read actual local Facade state from the existing fenced health endpoint."""
    _m = _facade()
    connection = _m.http.client.HTTPConnection("127.0.0.1", 8089, timeout=5)
    try:
        connection.request(
            "GET", "/api/server/health", headers={"Host": _m.urlsplit(config["origin"]).netloc}
        )
        response = connection.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise _m.UpdateBlocked("event_upgrade_mcp_health_unknown")
        value = _m.json.loads(raw)
        if not isinstance(value, dict):
            raise _m.UpdateBlocked("event_upgrade_mcp_health_unknown")
        return value
    except (OSError, ValueError, _m.http.client.HTTPException) as error:
        _m.log.warning("event_upgrade_mcp_health_unverified error_type=%s", type(error).__name__)
        raise _m.UpdateBlocked("event_upgrade_mcp_health_unknown") from error
    finally:
        connection.close()


def target_manifest(state):
    _m = _facade()
    manifest = {**state["manifest"], "code_commit": state["target"]}
    if state.get("mode") == _m.FINGPT_MODE:
        manifest["alphadesk_qa"] = True
    if state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE:
        manifest["weknora_origin"] = _m.LOCAL_KNOWLEDGE_ORIGIN
    if state.get("mode") == _m.ASSET_V5_MODE:
        manifest["web_lock_sha256"] = _m.ASSET_V5_WEB_LOCK_SHA256
    elif state.get("mode") == _m.ASSET_V6_MODE:
        manifest["web_lock_sha256"] = _m.ASSET_V6_WEB_LOCK_SHA256
    elif state.get("mode") == _m.ASSET_V7_MODE:
        manifest["web_lock_sha256"] = _m.ASSET_V7_WEB_LOCK_SHA256
    elif state.get("mode") == _m.ASSET_V9_MODE:
        manifest["web_lock_sha256"] = _m.ASSET_V9_WEB_LOCK_SHA256
    elif state.get("mode") == _m.ASSET_V8_MODE:
        manifest["web_lock_sha256"] = _m.ASSET_V8_WEB_LOCK_SHA256
    elif state.get("mode") == _m.MARKET_HISTORY_MODE:
        manifest["web_lock_sha256"] = _m.MARKET_HISTORY_WEB_LOCK_SHA256
    elif state.get("mode") == _m.MARKET_TERMINAL_MODE:
        manifest["web_lock_sha256"] = _m.MARKET_TERMINAL_WEB_LOCK_SHA256
    elif state.get("mode") == _m.MARKET_PREVIEW_MODE:
        manifest["web_lock_sha256"] = _m.MARKET_PREVIEW_WEB_LOCK_SHA256
    elif state.get("mode") in {_m.MARKET_LIVE_V2_MODE, _m.MARKET_DAILY_MODE}:
        manifest["web_lock_sha256"] = _m.MARKET_LIVE_V2_WEB_LOCK_SHA256
    elif state.get("mode") == _m.MARKET_LIVE_MODE:
        manifest["web_lock_sha256"] = _m.MARKET_LIVE_WEB_LOCK_SHA256
    elif state.get("mode") in {_m.EVENT_MODE, _m.UNIFIED_NAVIGATION_MODE}:
        manifest["web_lock_sha256"] = _m.EVENT_WEB_LOCK_SHA256
    elif state.get("mode") == _m.MARKET_BREADTH_MODE:
        manifest["web_lock_sha256"] = _m.MARKET_BREADTH_WEB_LOCK_SHA256
    if state.get("mode") == _m.ETF_WEEKLY_ADMISSION_MODE:
        manifest["web_lock_sha256"] = _m.ETF_WEEKLY_ADMISSION_WEB_LOCK_SHA256
    elif state.get("mode") == _m.ETF_WEEKLY_ADMISSION_V2_MODE:
        manifest["web_lock_sha256"] = _m.ETF_WEEKLY_ADMISSION_V2_WEB_LOCK_SHA256
    return manifest


def post_deploy_rollback(state):
    return state.get("fingpt_post_deploy_rollback") or state.get(
        "local_knowledge_post_deploy_rollback"
    )


def primary_fence_record(state):
    _m = _facade()
    if _m.post_deploy_rollback(state):
        # The immutable primary supervisor must not adopt this rollback. File
        # presence fences Host requests, while the joint operator owns recovery.
        return {
            "phase": (
                "local-knowledge-dual-rollback"
                if state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE
                else "fingpt-dual-rollback"
            ),
            "transaction": state["transaction"],
            "target": state["target"],
        }
    return {
        **{
            key: state[key]
            for key in ("previous", "target", "new_wheel", "old_wheel", "manifest", "proof")
        },
        "phase": "switching",
    }


def validate_configuration(home, state):
    _m = _facade()
    _m.verify_rollback_mcp_disabled(state.get("mode"), state.get("gateway_config"))
    if state.get("mode") in _m.ATTACHED_MCP_PRESERVATION_MODES:
        _m.verify_research_bot_execution(state["gateway_config"])
    actual = _m.read_json(home / "resident/config.json")
    next_config = (
        _m.validate_trial_rebind(state) if state.get("mode") in _m.TRIAL_MODES else state["config"]
    )
    if actual not in (state["config"], next_config, {**next_config, "baseline": state["target"]}):
        raise _m.UpdateBlocked("model_upgrade_configuration_changed")
    manifest = _m.read_json(home / "install/manifest.json")
    if manifest not in (state["manifest"], _m.target_manifest(state)):
        raise _m.UpdateBlocked("model_upgrade_manifest_changed")
    gateway = _m.read_json(home / "server/resident.json")
    if not any(
        _m.gateway_configuration_matches(state, gateway, previous) for previous in (True, False)
    ):
        raise _m.UpdateBlocked("model_upgrade_gateway_configuration_changed")
    pending = home / "resident/transaction.json"
    if pending.exists() and _m.read_json(pending) != _m.primary_fence_record(state):
        raise _m.UpdateBlocked("model_upgrade_primary_journal_changed")


def build_release_wheel(project: Path, source: Path, output: Path) -> dict:
    """Build release assets without writing to either live or candidate Git checkout."""
    _m = _facade()
    component = source / "app/research_web"
    frontends = {
        "qa": component / "qa_frontend",
        "shell": component / "ui_frontend",
    }
    bundles = [name for name, path in frontends.items() if path.exists() or path.is_symlink()]
    if not bundles:
        return _m.c.build_wheel(project, source, output)

    _m.c.private_root(output)
    sha = _m.c.git(source, "rev-parse", "HEAD")
    _m.c.clean(source, sha)
    python = str(project / ".venv/bin/python")
    binding = output / "binding.json"
    wheels = list(output.glob("research_workbench-*.whl"))
    if wheels and (
        len(wheels) != 1
        or _m.read_json(binding) != {"source": sha, "sha256": _m.c.digest(wheels[0])}
    ):
        raise _m.UpdateBlocked("resident_wheel_source_mismatch")

    with _m.tempfile.TemporaryDirectory(dir=output, prefix=".qa-wheel-") as temporary:
        staging = _m.Path(temporary)
        if not wheels:
            tree = staging / "source"
            tree.mkdir()
            archive_path = staging / "source.tar"
            _m.c.git(source, "archive", "--format=tar", f"--output={archive_path}", sha)
            try:
                with _m.tarfile.open(archive_path, "r:") as archive:
                    archive.extractall(tree, filter="data")
                archive_path.unlink()
            except (OSError, _m.tarfile.TarError) as exc:
                raise _m.UpdateBlocked("resident_qa_source_archive_invalid") from exc
            _m.c.run(
                [
                    python,
                    "-I",
                    "-B",
                    "-c",
                    (
                        "import sys; from pathlib import Path; sys.path.insert(0, str(Path.cwd())); "
                        "from scripts.setup_web import SetupWebInstaller; "
                        "installer = SetupWebInstaller(project_root=Path.cwd(), "
                        "data_home=Path(sys.argv[1])); "
                        + "; ".join(f"installer.build_{name}_assets()" for name in bundles)
                    ),
                    str(staging / "build-cache"),
                ],
                cwd=tree,
                timeout=450 * len(bundles),
            )
            _m.c.run(
                [
                    python,
                    "-I",
                    "-m",
                    "pip",
                    "wheel",
                    "--no-index",
                    "--no-deps",
                    "--no-build-isolation",
                    "--wheel-dir",
                    str(staging),
                    str(tree),
                ],
                timeout=300,
            )
            wheels = list(staging.glob("research_workbench-*.whl"))
        if len(wheels) != 1:
            raise _m.UpdateBlocked("resident_wheel_ambiguous")
        wheel = wheels[0]
        try:
            with _m.zipfile.ZipFile(wheel) as archive:
                files = archive.namelist()
                needed = {"app/research_web/main.py"}
                if "qa" in bundles:
                    needed.add("app/research_web/qa_worker/worker.mjs")
                for name in bundles:
                    needed.update(
                        f"app/research_web/ui/{name}-dist/{asset}"
                        for asset in (
                            f"{name}.js",
                            f"{name}.css",
                            "THIRD_PARTY_LICENSES.md",
                            "build.json",
                        )
                    )
                if any(files.count(name) != 1 for name in needed) or archive.testzip() is not None:
                    raise ValueError("incomplete frontend wheel")
                excluded = tuple(f"app/research_web/{frontends[name].name}/" for name in bundles)
                if any(name.startswith(excluded) for name in files):
                    raise ValueError("frontend source leaked into runtime wheel")
        except (OSError, ValueError, _m.zipfile.BadZipFile) as exc:
            code = (
                "resident_frontend_wheel_invalid"
                if "shell" in bundles
                else "resident_qa_wheel_invalid"
            )
            _m.log.error("%s error_type=%s", code, type(exc).__name__)
            raise _m.UpdateBlocked(code) from exc
        _m.c.clean(source, sha)
        digest = _m.c.digest(wheel)
        if wheel.parent == staging:
            destination = output / wheel.name
            wheel.replace(destination)
            wheel = destination
        _m.c.atomic(binding, {"source": sha, "sha256": digest})
    return {"path": str(wheel), "sha256": digest}
