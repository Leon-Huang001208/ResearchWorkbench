"""FinGPT and local-knowledge post-deploy rollback capsule helpers."""

from __future__ import annotations

import sys


def _facade():
    module = sys.modules.get(f"{__package__}.model_provider_upgrade")
    if module is not None:
        return module
    from . import model_provider_upgrade

    return model_provider_upgrade


def fingpt_rollback_capsule(home, target):
    _m = _facade()
    if not _m.g.SHA.fullmatch(target or ""):
        raise _m.UpdateBlocked("fingpt_rollback_target_invalid")
    return home / "resident/artifacts" / target / "fingpt-rollback.json"


def local_knowledge_rollback_capsule(home, target):
    _m = _facade()
    if not _m.g.SHA.fullmatch(target or ""):
        raise _m.UpdateBlocked("local_knowledge_rollback_target_invalid")
    return home / "resident/artifacts" / target / "local-knowledge-rollback.json"


def close_fingpt_rollback(home, state):
    """Release only the accepted rollback transaction's remaining fences."""
    _m = _facade()
    root, server = home / "resident", home / "server"
    _m.BirthFence.recover(server, expected=state["transaction"])
    (root / "transaction.json").unlink(missing_ok=True)
    _m.c.sync_directory(root)
    (server / "run/gateway-upgrade.json").unlink()
    _m.c.sync_directory(server / "run")


def resume_fingpt_rollback_completion(home, state):
    _m = _facade()
    if not _m.post_deploy_rollback(state) or state["phase"] != "verify_previous":
        return None
    local_knowledge = state.get("mode") == _m.LOCAL_KNOWLEDGE_MODE
    prefix = "local_knowledge" if local_knowledge else "fingpt"
    root, server = home / "resident", home / "server"
    result_file = server / "run/model-upgrade-result.json"
    record = _m.read_json(result_file) if result_file.exists() else {}
    if record.get("transaction") != state["transaction"]:
        if not (root / "transaction.json").is_file():
            raise _m.UpdateBlocked(f"{prefix}_rollback_completion_unverified")
        return None
    previous = state["previous"]
    quarantine = root / "quarantine.json"
    quarantine_verified = (
        _m.read_json(quarantine) == {"sha": state["target"]}
        if local_knowledge
        else not quarantine.exists() or _m.read_json(quarantine).get("sha") != state["target"]
    )
    if (
        record.get("status") != "rolled_back"
        or record.get("target") != state["target"]
        or record.get("revision") != previous
        or record.get("preserved") is not True
        or _m.read_json(root / "accepted.json") != state["accepted"]
        or _m.read_json(root / "candidate.json") != state["candidate_before"]
        or _m.read_json(root / "config.json") != state["config"]
        or not quarantine_verified
        or _m.read_json(home / "install/manifest.json") != state["manifest"]
        or not _m.gateway_configuration_matches(state, _m.read_json(server / "resident.json"), True)
    ):
        raise _m.UpdateBlocked(f"{prefix}_rollback_completion_unverified")
    for role in ("primary", "gateway"):
        _m.c.clean(_m.Path(state[role + "_project"]), previous)
    _m.g.health(state["gateway_config"], fenced=True)
    primary = _m.request_json(
        f"http://127.0.0.1:{state['config']['web_port']}/api/research/resident"
    )
    private = _m.request_json(state["config"]["private_origin"] + "/api/server/health")
    if (
        primary.get("enabled") is not True
        or private.get("status") != "ready"
        or private.get("primary_last_verified") is not True
        or private.get("deployment_fenced") is not True
        or any(
            value.get("revision") != previous
            or value.get("alphadesk_qa", False)
            is not (old.get("alphadesk_qa", False) if local_knowledge else False)
            for value, old in zip((primary, private), (state["manifest"], state["gateway_config"]))
        )
    ):
        raise _m.UpdateBlocked(f"{prefix}_rollback_completion_health_unverified")
    if local_knowledge:
        _m.Operations(home, state, None, None, None).research_bot_gateway_health(
            previous=True, fenced=True
        )
    _m.c.record(root, "rolled_back", deployed=previous)
    _m.close_fingpt_rollback(home, state)
    return record


def load_fingpt_rollback(home, config, target, *, mode="reviewed-fingpt-alphadesk-v1"):
    _m = _facade()
    local_knowledge = mode == _m.LOCAL_KNOWLEDGE_MODE
    prefix = "local_knowledge" if local_knowledge else "fingpt"
    root = home / "resident"
    accepted = _m.read_json(root / "accepted.json")
    capsule = (
        _m.local_knowledge_rollback_capsule(home, target)
        if local_knowledge
        else _m.fingpt_rollback_capsule(home, target)
    )
    seal = accepted.get(f"{prefix}_rollback_sha256")
    if (
        accepted.get("target") != target
        or config.get("baseline") != target
        or not isinstance(seal, str)
        or not _m.re.fullmatch(r"[a-f0-9]{64}", seal)
    ):
        raise _m.UpdateBlocked(f"{prefix}_rollback_acceptance_unverified")
    from . import trial_successor

    try:
        raw, identity = trial_successor._private(capsule)
        if identity["sha256"] != seal:
            raise ValueError
        state = _m.json.loads(raw)
        if not isinstance(state, dict):
            raise TypeError
    except (_m.UpdateBlocked, ValueError, TypeError) as error:
        raise _m.UpdateBlocked(f"{prefix}_rollback_capsule_changed") from error
    if (state.get("mode"), state.get("target"), state.get("previous")) != (
        mode,
        target,
        accepted.get("previous"),
    ):
        raise _m.UpdateBlocked(f"{prefix}_rollback_capsule_changed")
    if config != {**state["config"], "baseline": target} or any(
        state[key] != accepted.get(key) for key in ("new_wheel", "old_wheel", "manifest", "proof")
    ):
        raise _m.UpdateBlocked(f"{prefix}_rollback_acceptance_changed")
    if _m.read_json(home / "install/manifest.json") != _m.target_manifest(state) or (
        not _m.gateway_configuration_matches(
            state, _m.read_json(home / "server/resident.json"), False
        )
    ):
        raise _m.UpdateBlocked(f"{prefix}_rollback_live_configuration_changed")
    for role in ("primary", "gateway"):
        _m.c.clean(_m.Path(state[role + "_project"]), target)
    gateway = _m.gateway_configuration(state)
    _m.verify_fingpt_rollback_retention(home)
    _m.verify_primary(home, target, mode)
    _m.g.health(gateway, fenced=False)
    observations = (
        _m.request_json(f"http://127.0.0.1:{config['web_port']}/api/research/resident"),
        _m.request_json(config["private_origin"] + "/api/server/health"),
    )
    for observed, old in zip(observations, (state["manifest"], state["gateway_config"])):
        qa_changed = (
            observed.get("alphadesk_qa", False) is not old.get("alphadesk_qa", False)
            if local_knowledge
            else observed.get("alphadesk_qa") is not True
        )
        if observed.get("revision") != target or qa_changed:
            raise _m.UpdateBlocked(f"{prefix}_rollback_live_revision_unverified")
    if local_knowledge:
        _m.Operations(home, state, None, None, None).research_bot_gateway_health(
            previous=False, fenced=False
        )
    state.update(
        phase="preparing",
        transaction=str(_m.uuid4()),
        model_before=_m.model_metadata(config),
        before=_m.g.preservation(home),
        asset_index_before=_m.asset_index_snapshot(home),
        **{f"{prefix}_post_deploy_rollback": True},
    )
    _m.validate_state(home, state)
    _m.g.journal_preflight(state)
    return state


def load_local_knowledge_rollback(home, config, target):
    _m = _facade()
    return _m.load_fingpt_rollback(home, config, target, mode=_m.LOCAL_KNOWLEDGE_MODE)
