"""Account-owned strategy research contracts for archive IO, execution and pagination."""

import hashlib
import io
import json
import sqlite3
import struct
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.strategy_validation import engine, routes, storage
from app.research_web.strategy_validation.routes import router

BASE = "/api/research/strategy-validation"
ACTION = {"X-Research-User-Action": "?1"}
ZIP_HEADERS = {**ACTION, "Content-Type": "application/zip"}
RUN_HEADERS = {**ACTION, "Idempotency-Key": "study-fixture-1"}


def _client(root):
    root.mkdir(exist_ok=True)
    app = FastAPI()
    app.state.research = SimpleNamespace(store=SimpleNamespace(root=root))
    app.include_router(router)
    return TestClient(app)


def _archive(files, extra=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, raw in files.items():
            prefix = "" if name == "data-spec.json" else "data/"
            archive.writestr(f"exit-backtest/{prefix}{name}", raw)
        archive.writestr("exit-backtest/engine.py", b"raise RuntimeError('must never execute')")
        archive.writestr("exit-backtest/example-results/summary.csv", b"fabricated result")
        if extra:
            archive.writestr(*extra)
    return output.getvalue()


@pytest.fixture
def files(monkeypatch):
    fields = dict.fromkeys(storage.REFERENCES, b"ignored\n")
    spec = b'{"test":"test frozen input"}'
    monkeypatch.setattr(storage, "SPEC_DIGEST", storage.digest(spec))
    codes = [f"sh.{600000 + i}" for i in range(160)]
    fields["universe.csv"] = ("code\n" + "\n".join(codes) + "\n").encode()
    fields["stock-basic.csv"] = (
        "code,type\n" + "\n".join(f"{code},1" for code in codes) + "\n"
    ).encode()
    fields["calendar.csv"] = b"calendar_date,is_trading_day\n2022-01-04,1\n"
    bars = b"date,close\n2022-01-04,1.00\n"
    fields["bars-receipts.json"] = json.dumps(
        {code: {"rows": 1, "sha256": storage.digest(bars)} for code in codes}
    ).encode()
    return {
        **fields,
        **{f"bars/{code}.csv": bars for code in codes},
        "source.json": json.dumps(
            {
                "source": "BaoStock SDK",
                "source_doc": "https://baostock.com/baostock/index.php/Python_API文档",
                "spec_sha256": storage.digest(spec),
                "files": {name: storage.digest(blob) for name, blob in fields.items()},
            }
        ).encode(),
        "data-spec.json": spec,
    }


def _submit(client, raw):
    response = client.post(BASE + "/datasets", headers=ZIP_HEADERS, content=raw)
    assert response.status_code == 201, response.text
    assert response.json()["sha256"] == hashlib.sha256(raw).hexdigest()
    return response.json()


def _engine(path, config):
    assert sorted(path.iterdir()) and "dataset_id" not in config
    assert not (path / "engine.py").exists()
    assert not (path / "example-results").exists()
    events = [
        {
            "rule": config["rules"][0],
            "date": "2022-01-04",
            "ticker": "sh.600000",
            "hold_return": None,
            "sell_advantage": None,
            "open_executable": False,
            "control_ticker": None,
            "control_return": None,
            "match_distance": None,
        },
        {
            "rule": config["rules"][0],
            "date": "2022-01-05",
            "ticker": "sh.600000",
            "hold_return": -0.01,
            "sell_advantage": 0.02,
            "open_executable": True,
            "control_ticker": "sh.600001",
            "control_return": -0.02,
            "match_distance": 0.205,
        },
    ]
    return {"rules": [{"id": config["rules"][0]}], "coverage": {"raw_rows": 160}}, iter(events)


def _request(dataset, **overrides):
    return {"dataset_id": dataset["id"], "rules": ["sma5_close"], **overrides}


def test_frozen_input_retry_pagination_and_account_isolation(tmp_path, monkeypatch, files):
    root = tmp_path / "owner"
    client = _client(root)
    sibling = _client(tmp_path / "other")
    calls = []

    def calculate(path, config):
        calls.append(config)
        return _engine(path, config)

    monkeypatch.setattr(engine, "run_validation", calculate)
    assert client.get(BASE).json() == {"datasets": [], "runs": []}
    assert not (root / storage.FOLDER).exists()
    raw = _archive(files)
    dataset = _submit(client, raw)
    assert _submit(client, raw) == dataset
    with sqlite3.connect(root / storage.FOLDER / storage.DATABASE) as db:
        assert db.execute("SELECT count(*) FROM dataset_files").fetchone()[0] == len(files)
    posted = client.post(BASE + "/runs", headers=RUN_HEADERS, json=_request(dataset))
    assert posted.status_code == 201, posted.text
    run_id = posted.json()["id"]
    restored = _client(root)
    assert (
        restored.post(BASE + "/runs", headers=RUN_HEADERS, json=_request(dataset)).json()
        == posted.json()
    )
    assert len(calls) == 1
    conflict = restored.post(
        BASE + "/runs", headers=RUN_HEADERS, json=_request(dataset, horizon=10)
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "strategy_idempotency_conflict"
    detail = restored.get(f"{BASE}/runs/{run_id}").json()
    assert detail["research_only"] is True
    assert detail["historical_pit_verified"] is False
    page = restored.get(f"{BASE}/runs/{run_id}/events?rule=sma5_close&offset=1&limit=1").json()
    assert page == {
        "items": [
            {
                "rule": "sma5_close",
                "date": "2022-01-05",
                "ticker": "sh.600000",
                "hold_return": -0.01,
                "sell_advantage": 0.02,
                "open_executable": True,
                "control_ticker": "sh.600001",
                "control_return": -0.02,
                "match_distance": 0.205,
            }
        ],
        "total": 2,
        "offset": 1,
        "limit": 1,
    }
    assert sibling.get(BASE).json() == {"datasets": [], "runs": []}
    assert sibling.get(f"{BASE}/runs/{run_id}").status_code == 404
    assert (
        sibling.post(BASE + "/runs", headers=RUN_HEADERS, json=_request(dataset)).status_code == 404
    )
    assert sibling.get(f"{BASE}/runs/{run_id}/events?rule=sma5_close").status_code == 404


def test_reject_intent_media_archive_tamper_and_unbounded_config(tmp_path, files):
    client = _client(tmp_path)
    raw = _archive(files)
    assert client.post(BASE + "/datasets", content=raw).status_code == 403
    assert client.post(BASE + "/datasets", headers=ACTION, content=raw).status_code == 415
    traversal = _archive(files, ("exit-backtest/../owned.csv", b"invalid"))
    assert (
        client.post(BASE + "/datasets", headers=ZIP_HEADERS, content=traversal).status_code == 422
    )
    tampered = {**files, "bars/sh.600000.csv": b"date,close\n2022-01-04,2.00\n"}
    response = client.post(BASE + "/datasets", headers=ZIP_HEADERS, content=_archive(tampered))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "strategy_input_digest_mismatch"
    assert client.get(BASE).json() == {"datasets": [], "runs": []}
    dataset = _submit(client, _archive(files))
    for overrides in (
        {"rules": ["sma5_close", "sma5_close"]},
        {"rules": []},
        {"horizon": 30},
        {"horizon": True},
        {"high_window": 20.0},
        {"volume_ratio": 500},
        {"sell_cost_bps": 10.1},
        {"enable_production": True},
    ):
        request = _request(dataset, **overrides)
        response = client.post(BASE + "/runs", headers=RUN_HEADERS, json=request)
        assert response.status_code == 422, response.text
    assert client.get(BASE).json()["runs"] == []


def test_self_consistent_receipts_do_not_admit_non_mainboard_or_nonstock(tmp_path, files):
    client = _client(tmp_path)

    def seal(changed):
        source = json.loads(changed["source.json"])
        source["files"] = {name: storage.digest(changed[name]) for name in source["files"]}
        changed["source.json"] = json.dumps(source).encode()
        return _archive(changed)

    unsupported = dict(files)
    target = b"sh.600000"
    replacement = b"sz.300001"
    for name in ("universe.csv", "stock-basic.csv", "bars-receipts.json"):
        unsupported[name] = unsupported[name].replace(target, replacement)
    unsupported["bars/sz.300001.csv"] = unsupported.pop("bars/sh.600000.csv")
    nonstock = dict(files)
    nonstock["stock-basic.csv"] = nonstock["stock-basic.csv"].replace(
        b"sh.600000,1", b"sh.600000,2"
    )
    for archive in (seal(unsupported), seal(nonstock)):
        response = client.post(BASE + "/datasets", headers=ZIP_HEADERS, content=archive)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "strategy_frozen_scope_invalid"


def test_invalid_deflate_is_reported_as_archive_rejection(tmp_path, files):
    client = _client(tmp_path)
    raw = bytearray(_archive(files))
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        header = archive.getinfo("exit-backtest/data-spec.json").header_offset
    name_length, extra_length = struct.unpack_from("<HH", raw, header + 26)
    raw[header + 30 + name_length + extra_length] = 0x07
    response = client.post(BASE + "/datasets", headers=ZIP_HEADERS, content=bytes(raw))
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "strategy_archive_invalid"


def test_only_one_request_can_buffer_a_body(tmp_path, monkeypatch, files):
    client = _client(tmp_path)
    entered = Event()
    release = Event()
    original = routes._body

    async def hold_body(*args):
        entered.set()
        assert await routes.run_in_threadpool(release.wait, 5)
        return await original(*args)

    monkeypatch.setattr(routes, "_body", hold_body)
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(_submit, client, _archive(files))
        try:
            assert entered.wait(5)
            assert routes.active()
            with _client(tmp_path) as other:
                response = other.post(
                    BASE + "/datasets", headers=ZIP_HEADERS, content=_archive(files)
                )
            assert response.status_code == 409
            assert response.json()["error"]["code"] == "strategy_validation_busy"
        finally:
            release.set()
        first.result(timeout=10)
    assert not routes.active()


def test_failed_event_rolls_back_and_disconnected_worker_remains_active(
    tmp_path, monkeypatch, files
):
    client = _client(tmp_path)
    dataset = _submit(client, _archive(files))
    entered = Event()
    release = Event()

    def fail_after_event(path, config):
        result, items = _engine(path, config)

        def iterator():
            yield next(items)
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test synchronisation failed")
            raise ValueError("failed calculation")

        return result, iterator()

    monkeypatch.setattr(engine, "run_validation", fail_after_event)
    request = _request(dataset)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.post, BASE + "/runs", headers=RUN_HEADERS, json=request)
        try:
            assert entered.wait(5)
            assert storage.active()
            assert client.get(BASE).json()["runs"] == []
            busy = client.post(BASE + "/runs", headers=RUN_HEADERS, json=request)
            assert busy.status_code == 409
        finally:
            release.set()
        assert pending.result(timeout=5).status_code == 503
    assert not storage.active()
    assert client.get(BASE).json()["runs"] == []
    monkeypatch.setattr(engine, "run_validation", _engine)
    assert client.post(BASE + "/runs", headers=RUN_HEADERS, json=request).status_code == 201


# ---------------------------------------------------------------------------
# R29.5 C + R29.8: Trusted tenant principal, cross-process `request.state.user`
# isolation, revocation scenarios, and project-resume coordination
# ---------------------------------------------------------------------------


def _write_tenant_key(path, value: str):
    import os

    path.write_text(value, encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def test_r29_5_real_tenant_cannot_inherit_gateway_request_state_user(tmp_path, monkeypatch):
    """Prove gateway `request.state.user` neither crosses processes nor is inherited locally."""
    from types import SimpleNamespace

    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from app.research_web import strategy_experiment_access as access

    # Simulate real multi-process split:
    # 1) Gateway app sets `request.state.user` after session auth and forwards only
    #    allowlisted headers (`X-RWB-Tenant-Gateway-Key`), never `request.state`.
    # 2) Separate tenant backend app runs with `RWB_TENANT_MODE=1` and process bindings.
    tenant_app = FastAPI()

    @tenant_app.get("/probe")
    def tenant_probe(request: Request):
        has_state_user = hasattr(request.state, "user")
        try:
            principal = access.resolve_trusted_tenant_principal(request)
        except access.StrategyAccessError as exc:
            return {
                "ok": False,
                "code": exc.code,
                "status": exc.status,
                "has_state_user": has_state_user,
            }
        return {
            "ok": True,
            "subject": principal.subject,
            "workspace_id": principal.workspace_id,
            "generation": principal.generation,
            "manager_instance": principal.manager_instance,
            "has_state_user": has_state_user,
        }

    key_value = "k" * 48
    key_file = _write_tenant_key(tmp_path / "gateway.key", key_value)
    tenant_client = TestClient(tenant_app)

    gateway_app = FastAPI()

    @gateway_app.middleware("http")
    async def gateway_auth(request: Request, call_next):
        request.state.user = SimpleNamespace(id="alice", username="alice")
        return await call_next(request)

    @gateway_app.get("/proxy-probe")
    def gateway_proxy(request: Request, forward_key: bool = True):
        assert request.state.user.id == "alice"
        # Mirror `multiuser/gateway.py`: forward only allowlisted headers + gateway key.
        forwarded_headers = {}
        if forward_key:
            forwarded_headers["X-RWB-Tenant-Gateway-Key"] = key_value
        for spoof in ("X-RWB-Tenant-User", "X-RWB-Page-User", "X-Workspace-Id", "X-Delegated-By"):
            if spoof in request.headers:
                forwarded_headers[spoof] = request.headers[spoof]
        return tenant_client.get("/probe", headers=forwarded_headers).json()

    gw_client = TestClient(gateway_app)

    # Case A: Tenant mode enabled, valid gateway key + process bindings -> backend never sees
    # gateway `request.state.user` yet resolves authoritative tenant binding cleanly.
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "alice")
    monkeypatch.setenv("RWB_TENANT_GENERATION", "a" * 32)
    monkeypatch.setenv("RWB_TENANT_MANAGER_INSTANCE", "m" * 32)
    monkeypatch.delenv("RWB_TENANT_WORKSPACE", raising=False)

    res_ok = gw_client.get(
        "/proxy-probe",
        headers={
            "X-RWB-Tenant-User": "bob",
            "X-RWB-Page-User": "bob",
            "X-Workspace-Id": "ws_spoof",
            "X-Delegated-By": "sponsor_admin",
        },
    ).json()
    assert res_ok["ok"] is True
    assert res_ok["has_state_user"] is False
    assert res_ok["subject"] == "alice"
    assert res_ok["workspace_id"] == "research"
    assert res_ok["generation"] == "a" * 32
    assert res_ok["manager_instance"] == "m" * 32

    # Case B: Missing gateway key fails closed even though gateway had authenticated `request.state.user`.
    res_no_key = gw_client.get("/proxy-probe", params={"forward_key": "false"}).json()
    assert res_no_key["ok"] is False
    assert res_no_key["status"] == 403
    assert res_no_key["code"] == "tenant_backend_auth_denied"
    assert res_no_key["has_state_user"] is False

    # Case C: Even in-process (non-tenant mode) setting `request.state.user` is NEVER accepted.
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    local_app = FastAPI()

    @local_app.middleware("http")
    async def inject_only_state_user(request: Request, call_next):
        request.state.user = SimpleNamespace(id="alice")
        return await call_next(request)

    @local_app.get("/local-probe")
    def local_probe(request: Request):
        try:
            access.resolve_trusted_tenant_principal(request)
        except access.StrategyAccessError as exc:
            return {"ok": False, "code": exc.code, "status": exc.status}
        return {"ok": True}

    local_res = TestClient(local_app).get("/local-probe").json()
    assert local_res == {"ok": False, "code": "principal_unauthenticated", "status": 403}


def test_r29_5_r29_8_project_resume_revocation_and_redaction(tmp_path, monkeypatch):
    """Coordinate with R29.8 project resume: verify tenant binding, revocation, and zero title leak."""
    import os
    from types import SimpleNamespace

    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from app.research_web import strategy_experiment_access as access
    from app.research_web.store import StoreError

    key_value = "s" * 48
    key_file = _write_tenant_key(tmp_path / "gateway.key", key_value)
    gen_v1 = "1" * 32
    mgr_v1 = "2" * 32

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "alice")
    monkeypatch.setenv("RWB_TENANT_GENERATION", gen_v1)
    monkeypatch.setenv("RWB_TENANT_MANAGER_INSTANCE", mgr_v1)
    monkeypatch.delenv("RWB_TENANT_WORKSPACE", raising=False)

    exp_id = "exp_" + "a" * 16
    frozen_ver = "v1:" + "b" * 64

    class _FakeStrategyError(Exception):
        def __init__(self, code: str, status: int = 403):
            super().__init__(code)
            self.code = code
            self.status = status

    class _FakeStore:
        def __init__(self, root):
            self.root = root

    class _FakeAuthorizedPrincipal:
        def __init__(self, *, subject, workspace_id, granted_by, generation=None):
            self.subject = subject
            self.workspace_id = workspace_id
            self.granted_by = granted_by
            self.generation = generation

    revocation_hook_calls = []
    scenario = {"mutate_mid_flight": None, "status_503": False, "visible_to": "alice"}

    def fake_verify_experiment_access(
        store,
        *,
        principal,
        experiment_id,
        frozen_version,
        require_fully_reproducible=False,
        revocation_check=None,
    ):
        assert isinstance(store, _FakeStore)
        assert isinstance(principal, _FakeAuthorizedPrincipal)
        if scenario["status_503"]:
            raise _FakeStrategyError("strategy_experiments_storage_corrupt", 503)
        if revocation_check is not None:
            ok1 = revocation_check(principal)
            revocation_hook_calls.append(("before", ok1))
            if not ok1:
                raise _FakeStrategyError("principal_revoked", 403)
        if scenario["mutate_mid_flight"] == "delete_key":
            key_file.unlink(missing_ok=True)
        elif scenario["mutate_mid_flight"] == "rotate_generation":
            monkeypatch.setenv("RWB_TENANT_GENERATION", "9" * 32)
        elif scenario["mutate_mid_flight"] == "rotate_key":
            _write_tenant_key(key_file, "z" * 48)
        if revocation_check is not None:
            ok2 = revocation_check(principal)
            revocation_hook_calls.append(("after", ok2))
            if not ok2:
                raise _FakeStrategyError("principal_revoked", 403)
        visible = (
            principal.subject == scenario["visible_to"] and principal.workspace_id == "research"
        )
        return SimpleNamespace(
            visible=visible,
            valid=visible,
            integrity_ok=visible,
            reason="ok" if visible else "experiment_not_visible",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status="reproducible" if visible else None,
            title="绝密策略实验标题",
            owner_subject="alice",
        )

    fake_api = SimpleNamespace(
        AuthorizedPrincipal=_FakeAuthorizedPrincipal,
        StrategyExperimentStore=_FakeStore,
        StrategyExperimentError=_FakeStrategyError,
        verify_experiment_access=fake_verify_experiment_access,
    )

    app = FastAPI()
    app.state.research = SimpleNamespace(store=SimpleNamespace(root=tmp_path / "account"))
    live_grant = {"active": True}

    @app.get("/resume-check")
    def resume_check(request: Request, exp: str = exp_id, ver: str = frozen_ver):
        verdict = access.verify_project_experiment_reference(
            request,
            experiment_id=exp,
            frozen_version=ver,
            revocation_check=lambda _p: live_grant["active"],
            api_module=fake_api,
        )
        return verdict.to_dict()

    @app.get("/resume-callback")
    def resume_callback(request: Request):
        verifier = access.make_project_experiment_verifier(
            request,
            revocation_check=lambda _p: live_grant["active"],
            api_module=fake_api,
        )
        return {"allowed": verifier({"experiment_id": exp_id, "frozen_version": frozen_ver})}

    client = TestClient(app)
    gw_headers = {"X-RWB-Tenant-Gateway-Key": key_value}

    # 1. Authorized tenant resume succeeds and NEVER leaks restricted title or owner_subject
    ok = client.get("/resume-check", headers=gw_headers)
    assert ok.status_code == 200
    body = ok.json()
    assert body["allowed"] is True
    assert body["visible"] is True
    assert body["valid"] is True
    assert body["integrity_ok"] is True
    assert body["reason"] == "ok"
    assert "绝密策略实验标题" not in ok.text
    assert "owner_subject" not in body
    assert revocation_hook_calls == [("before", True), ("after", True)]

    # 2. `make_project_experiment_verifier` matches `ProjectPlan(..., verify=...)` contract
    cb_ok = client.get("/resume-callback", headers=gw_headers)
    assert cb_ok.status_code == 200 and cb_ok.json() == {"allowed": True}

    # `resolve_experiment_store` caches and reuses the same Store instance for the same root
    fake_req = SimpleNamespace(app=app)
    s1 = access.resolve_experiment_store(fake_req, api_module=fake_api)  # type: ignore[arg-type]
    s2 = access.resolve_experiment_store(fake_req, api_module=fake_api)  # type: ignore[arg-type]
    assert s1 is s2

    # 3. Account/grant revocation via live callback fails closed with zero leak
    live_grant["active"] = False
    revoked = client.get("/resume-check", headers=gw_headers)
    assert revoked.status_code == 200
    assert revoked.json()["allowed"] is False
    assert revoked.json()["reason"] == "principal_revoked"
    assert "绝密策略实验标题" not in revoked.text
    live_grant["active"] = True

    # 4. Mid-flight gateway key deletion (revocation) caught on second check -> fail-closed
    scenario["mutate_mid_flight"] = "delete_key"
    del_res = client.get("/resume-check", headers=gw_headers).json()
    assert del_res["allowed"] is False
    assert del_res["reason"] == "principal_revoked"
    _write_tenant_key(key_file, key_value)

    # 5. Mid-flight gateway key rotation caught -> fail-closed
    scenario["mutate_mid_flight"] = "rotate_key"
    rot_res = client.get("/resume-check", headers=gw_headers).json()
    assert rot_res["allowed"] is False
    assert rot_res["reason"] == "principal_revoked"
    _write_tenant_key(key_file, key_value)

    # 6. Mid-flight tenant generation switch caught -> fail-closed
    scenario["mutate_mid_flight"] = "rotate_generation"
    gen_res = client.get("/resume-check", headers=gw_headers).json()
    assert gen_res["allowed"] is False
    assert gen_res["reason"] == "principal_revoked"
    monkeypatch.setenv("RWB_TENANT_GENERATION", gen_v1)
    scenario["mutate_mid_flight"] = None

    # 7. Weak gateway key file permissions (not 0600) fail closed as `tenant_binding_revoked`
    os.chmod(key_file, 0o644)
    perm_res = client.get("/resume-check", headers=gw_headers).json()
    assert perm_res["allowed"] is False
    assert perm_res["reason"] == "tenant_binding_revoked"
    os.chmod(key_file, 0o600)

    # 8. Invalid `RWB_TENANT_MODE` fails closed
    monkeypatch.setenv("RWB_TENANT_MODE", "true")
    bad_mode = client.get("/resume-check", headers=gw_headers).json()
    assert bad_mode["allowed"] is False
    assert bad_mode["reason"] == "tenant_mode_invalid"
    monkeypatch.setenv("RWB_TENANT_MODE", "1")

    # 9. In-process `request.state.strategy_principal` mismatch (sponsor delegation attempt) fails closed
    mismatch_app = FastAPI()
    mismatch_app.state.research = app.state.research

    @mismatch_app.middleware("http")
    async def inject_wrong_principal(request: Request, call_next):
        request.state.strategy_principal = access.TrustedTenantPrincipal(
            subject="bob", workspace_id="research", generation=gen_v1, manager_instance=mgr_v1
        )
        return await call_next(request)

    @mismatch_app.get("/mismatch")
    def mismatch_endpoint(request: Request):
        return access.verify_project_experiment_reference(
            request, experiment_id=exp_id, frozen_version=frozen_ver, api_module=fake_api
        ).to_dict()

    mis_res = TestClient(mismatch_app).get("/mismatch", headers=gw_headers).json()
    assert mis_res["allowed"] is False
    assert mis_res["reason"] == "tenant_principal_mismatch"

    # 10. Backend 503 storage error surfaces as `StoreError(503)` in `make_project_experiment_verifier`
    scenario["status_503"] = True
    try:
        verifier = access.make_project_experiment_verifier(
            SimpleNamespace(
                app=app,
                headers={"X-RWB-Tenant-Gateway-Key": key_value},
                state=SimpleNamespace(),
            ),  # type: ignore[arg-type]
            api_module=fake_api,
        )
        verifier({"experiment_id": exp_id, "frozen_version": frozen_ver})
        raise AssertionError("expected StoreError(503)")
    except StoreError as exc:
        assert exc.status == 503
        assert exc.code == "experiment_check_failed"
    scenario["status_503"] = False

    # 11. Graceful fail-closed when `strategy_experiments` module is not yet merged
    monkeypatch.setattr(access, "_load_strategy_experiments", lambda _api=None: None)
    unavail = client.get("/resume-check", headers=gw_headers).json()
    assert unavail["allowed"] is False
    assert unavail["reason"] == "strategy_experiments_unavailable"


def test_r29_5_r29_8_review_regressions_edge_cases(tmp_path, monkeypatch):
    """Cover P1/P2 regressions: shared `_resolve_store`, non-ASCII header, whitespace mode, TOCTOU post-check."""
    from types import SimpleNamespace

    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from app.research_web import strategy_experiment_access as access
    from app.research_web.store import StoreError

    key_value = "p" * 48
    key_file = _write_tenant_key(tmp_path / "gateway.key", key_value)
    gen_v1 = "3" * 32
    mgr_v1 = "4" * 32
    exp_id = "exp_" + "d" * 16
    frozen_ver = "v1:" + "e" * 64

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "alice")
    monkeypatch.setenv("RWB_TENANT_GENERATION", gen_v1)
    monkeypatch.setenv("RWB_TENANT_MANAGER_INSTANCE", mgr_v1)
    monkeypatch.delenv("RWB_TENANT_WORKSPACE", raising=False)

    class _MockErr(Exception):
        def __init__(self, code: str, status: int):
            super().__init__(code)
            self.code = code
            self.status = status

    class _MockStore:
        pass

    shared_store = _MockStore()
    delegate_calls = {"n": 0, "fail_503": False}

    def fake_private_resolve_store(request):
        delegate_calls["n"] += 1
        if delegate_calls["fail_503"]:
            raise _MockErr("strategy_experiments_store_unavailable", 503)
        return shared_store

    mode_flag = {"visible": False, "mutate_manager_no_recheck": False}

    def fake_verify_no_recheck(
        store,
        *,
        principal,
        experiment_id,
        frozen_version,
        require_fully_reproducible=False,
        revocation_check=None,
    ):
        # Intentionally does NOT invoke `revocation_check` to prove independent post-check catches TOCTOU.
        assert store is shared_store
        if mode_flag["mutate_manager_no_recheck"]:
            monkeypatch.setenv("RWB_TENANT_MANAGER_INSTANCE", "9" * 32)
        visible = mode_flag["visible"]
        return SimpleNamespace(
            visible=visible,
            valid=visible,
            integrity_ok=visible,
            reason="ok" if visible else "experiment_not_visible",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status="reproducible" if visible else None,
            title="不可泄露的跨主体标题",
        )

    fake_api = SimpleNamespace(
        StrategyExperimentStore=_MockStore,
        StrategyExperimentError=_MockErr,
        _resolve_store=fake_private_resolve_store,
        verify_experiment_access=fake_verify_no_recheck,
    )

    app = FastAPI()
    app.state.research = SimpleNamespace(store=SimpleNamespace(root=tmp_path / "acct"))

    @app.get("/check")
    def check(request: Request):
        return access.verify_project_experiment_reference(
            request, experiment_id=exp_id, frozen_version=frozen_ver, api_module=fake_api
        ).to_dict()

    @app.get("/check-ref-obj")
    def check_ref_obj(request: Request):
        verifier = access.make_project_experiment_verifier(request, api_module=fake_api)
        ref_obj = SimpleNamespace(experiment_id=exp_id, frozen_version=frozen_ver)
        return {"allowed": verifier(ref_obj)}

    client = TestClient(app)
    gw_headers = {"X-RWB-Tenant-Gateway-Key": key_value}

    # 1. Cross-account invisible experiment returns redacted `experiment_not_visible` and delegates to `_resolve_store`
    inv = client.get("/check", headers=gw_headers)
    assert inv.status_code == 200
    assert inv.json()["allowed"] is False
    assert inv.json()["visible"] is False
    assert inv.json()["reason"] == "experiment_not_visible"
    assert "不可泄露的跨主体标题" not in inv.text
    assert delegate_calls["n"] == 1

    # 2. `make_project_experiment_verifier` supports object-attribute ExperimentRef (as used by `project_plans.py`)
    mode_flag["visible"] = True
    assert client.get("/check-ref-obj", headers=gw_headers).json() == {"allowed": True}

    # 3. Non-ASCII (latin-1) `X-RWB-Tenant-Gateway-Key` fails closed with 403 code instead of TypeError 500
    latin1_req = SimpleNamespace(
        app=app,
        headers={"X-RWB-Tenant-Gateway-Key": "é" * 48},
        state=SimpleNamespace(),
    )
    latin1_verdict = access.verify_project_experiment_reference(
        latin1_req,  # type: ignore[arg-type]
        experiment_id=exp_id,
        frozen_version=frozen_ver,
        api_module=fake_api,
    )
    assert latin1_verdict.allowed is False
    assert latin1_verdict.reason == "tenant_backend_auth_denied"

    # 4. Whitespace-padded `RWB_TENANT_MODE=" 1 "` fails closed as `tenant_mode_invalid` (cannot bypass tenant auth)
    monkeypatch.setenv("RWB_TENANT_MODE", " 1 ")
    ws_mode = client.get("/check", headers=gw_headers).json()
    assert ws_mode["allowed"] is False
    assert ws_mode["reason"] == "tenant_mode_invalid"
    monkeypatch.setenv("RWB_TENANT_MODE", "1")

    # 5. Missing `RWB_TENANT_USER` fails closed as `tenant_subject_missing`
    monkeypatch.setenv("RWB_TENANT_USER", "")
    no_user = client.get("/check", headers=gw_headers).json()
    assert no_user["allowed"] is False
    assert no_user["reason"] == "tenant_subject_missing"
    monkeypatch.setenv("RWB_TENANT_USER", "alice")

    # 6. Independent post-check catches mid-flight `RWB_TENANT_MANAGER_INSTANCE` drift even when `api` skips recheck
    mode_flag["mutate_manager_no_recheck"] = True
    mgr_drift = client.get("/check", headers=gw_headers).json()
    assert mgr_drift["allowed"] is False
    assert mgr_drift["reason"] == "principal_revoked"
    mode_flag["mutate_manager_no_recheck"] = False
    monkeypatch.setenv("RWB_TENANT_MANAGER_INSTANCE", mgr_v1)

    # 7. Delegated `_resolve_store` 503 error converts to `StrategyAccessError(503)` -> `StoreError(503)`
    delegate_calls["fail_503"] = True
    try:
        verifier = access.make_project_experiment_verifier(
            SimpleNamespace(
                app=app,
                headers={"X-RWB-Tenant-Gateway-Key": key_value},
                state=SimpleNamespace(),
            ),  # type: ignore[arg-type]
            api_module=fake_api,
        )
        verifier(SimpleNamespace(experiment_id=exp_id, frozen_version=frozen_ver))
        raise AssertionError("expected StoreError(503)")
    except StoreError as exc:
        assert exc.status == 503
        assert exc.code == "experiment_check_failed"


def test_strategy_validation_enforces_strategy_experiment_access(tmp_path, monkeypatch):
    import os

    from app.research_web import strategy_experiment_access as access

    root = tmp_path / "tenant_store"
    root.mkdir()
    app = FastAPI()
    app.state.research = SimpleNamespace(store=SimpleNamespace(root=root))
    revoked = {"flag": False}
    app.state.strategy_principal_revocation_check = lambda _p: not revoked["flag"]
    app.include_router(router)
    client = TestClient(app)

    # 1. Invalid RWB_TENANT_MODE fails closed on strategy-validation
    monkeypatch.setenv("RWB_TENANT_MODE", "bogus")
    bad_val = client.get(BASE)
    assert bad_val.status_code == 403
    assert bad_val.json()["error"]["code"] == "tenant_mode_invalid"

    # 2. Tenant mode requires live gateway key on strategy-validation reads and writes
    key_file = tmp_path / "gw.key"
    key_value = "a" * 64
    key_file.write_text(key_value, encoding="utf-8")
    os.chmod(key_file, 0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "alice")
    monkeypatch.setenv("RWB_TENANT_WORKSPACE", "research")

    denied_read = client.get(BASE)
    assert denied_read.status_code == 403
    assert denied_read.json()["error"]["code"] == "tenant_backend_auth_denied"

    denied_write = client.post(
        BASE + "/runs",
        headers={**RUN_HEADERS, "Content-Type": "application/json"},
        content=b"{}",
    )
    assert denied_write.status_code == 403
    assert denied_write.json()["error"]["code"] == "tenant_backend_auth_denied"

    ok_read = client.get(BASE, headers={"X-RWB-Tenant-Gateway-Key": key_value})
    assert ok_read.status_code == 200, ok_read.text

    # 3. Cross-owner restriction denies unauthorized subject on strategy-validation
    app.state.strategy_validation_owner_subject = "bob"
    cross_owner = client.get(BASE, headers={"X-RWB-Tenant-Gateway-Key": key_value})
    assert cross_owner.status_code == 403
    assert cross_owner.json()["error"]["code"] == "strategy_access_denied"
    app.state.strategy_validation_owner_subject = "alice"

    # 4. Revocation callback blocks strategy-validation endpoints
    revoked["flag"] = True
    revoked_val = client.get(BASE, headers={"X-RWB-Tenant-Gateway-Key": key_value})
    assert revoked_val.status_code == 403
    assert revoked_val.json()["error"]["code"] == "principal_revoked"
    revoked["flag"] = False

    assert (
        access.resolve_trusted_tenant_principal(
            SimpleNamespace(
                headers={"X-RWB-Tenant-Gateway-Key": key_value},
                state=SimpleNamespace(),
            )  # type: ignore[arg-type]
        ).subject
        == "alice"
    )
