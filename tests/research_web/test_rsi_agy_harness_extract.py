"""Unit and integration tests for AGY Neon (`harness://builtin-agy`) RSI evidence extraction."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.discovery import news_center
from app.research_web.harness_registry.models import ResolvedHarnessSpec
from app.research_web.harness_registry.store import HarnessRegistryService
from app.research_web.research_rsi import controls, grants, sources
from app.research_web.store import Store, StoreError
from scripts import rsi_grants

DRAFTS = "/api/research/research-drafts"
FUTURE_EXPIRY = "2099-12-31T00:00:00+00:00"
PAST_EXPIRY = "2020-01-01T00:00:00+00:00"


def _make_pdf_bytes(*pages_text: str) -> bytes:
    from reportlab.pdfgen.canvas import Canvas

    buf = BytesIO()
    pdf = Canvas(buf)
    for text in pages_text:
        y = 750
        for line in text.splitlines() or [""]:
            pdf.drawString(50, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _make_executable_stub(path: Path) -> Path:
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _agy_profile(
    binary: str,
    *,
    enabled: bool = True,
    available: bool = True,
    kind: str = "local_cli",
    adapter_type: str = "antigravity",
    model_entries: list[dict] | None = None,
    available_models: list[str] | None = None,
    hidden_models: list[str] | None = None,
    timeout_seconds: int = 120,
) -> dict:
    if model_entries is None and available_models is None:
        model_entries = [
            {
                "id": "gemini-4-neon",
                "label": "Gemini Neon",
                "custom": False,
                "enabled": True,
                "favorite": False,
                "order": 0,
                "default_reasoning_effort": "high",
                "reasoning_levels": [
                    {"id": "low", "label": "Low", "model_id": "gemini-4-neon-low"},
                    {"id": "medium", "label": "Medium", "model_id": "gemini-4-neon-medium"},
                    {"id": "high", "label": "High", "model_id": "gemini-4-neon-high"},
                    {"id": "xhigh", "label": "Extra", "model_id": "gemini-4-neon-xhigh"},
                ],
            }
        ]
    return {
        "id": "builtin-agy",
        "harness_id": "builtin-agy",
        "name": "Antigravity",
        "kind": kind,
        "adapter_type": adapter_type,
        "adapter": adapter_type,
        "enabled": enabled,
        "available": available,
        "fingpt_supported": kind == "local_cli",
        "command": binary,
        "executable_path": binary,
        "resolved_command": binary,
        "model_entries": model_entries if model_entries is not None else [],
        "available_models": (
            available_models
            if available_models is not None
            else [e["id"] for e in (model_entries or []) if e.get("enabled", True)]
        ),
        "hidden_models": hidden_models or [],
        "timeout_seconds": timeout_seconds,
    }


class _FakeHarnessRegistry:
    def __init__(self, profiles: dict[str, dict], *, allow_access: bool = True):
        self._profiles = profiles
        self._allow_access = allow_access

    def require_access(self) -> None:
        if not self._allow_access:
            from app.research_web.harness_registry.models import HarnessAccessDenied

            raise HarnessAccessDenied()

    def resolve_for_fingpt(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        reasoning_effort: str | None = None,
        require_ready: bool = True,
    ) -> ResolvedHarnessSpec:
        from app.research_web.harness_registry.models import HarnessRegistryError
        from app.research_web.harness_registry.store import _resolve_model_and_effort

        self.require_access()
        profile = self._profiles.get(str(harness_id or ""))
        if not profile:
            raise HarnessRegistryError("未找到外部 Harness", "harness_not_found", 404)
        if not profile.get("enabled", True):
            raise HarnessRegistryError("Harness 已停用", "harness_disabled", 409)
        if require_ready and not profile.get("available", True):
            raise HarnessRegistryError("Harness 未就绪", "harness_unavailable", 409)
        if profile.get("kind") not in {"local_cli", "external_dsh"}:
            raise HarnessRegistryError("不支持的 Harness 类型", "harness_not_fingpt_supported", 422)
        concrete, base, effort = _resolve_model_and_effort(
            profile, str(model or ""), str(reasoning_effort or "")
        )
        return ResolvedHarnessSpec(
            harness_id=profile["id"],
            name=profile["name"],
            kind=profile["kind"],
            adapter=profile["adapter_type"],
            adapter_type=profile["adapter_type"],
            command=profile["command"],
            executable_path=profile["executable_path"],
            resolved_command=profile["resolved_command"],
            model=concrete,
            base_model=base,
            reasoning_effort=effort,
            timeout_seconds=int(profile.get("timeout_seconds") or 120),
            profile=profile,
        )


class _FakePopen:
    def __init__(
        self,
        *,
        stdout: str = "",
        stderr: str = "",
        returncode: int = 0,
        timeout: bool = False,
        on_spawn=None,
    ):
        self._stdout = stdout
        self._stderr = stderr
        self.returncode: int | None = None if timeout else returncode
        self._final_rc = returncode
        self._timeout = timeout
        self._on_spawn = on_spawn
        self.pid = 999999
        self.killed = False
        self.calls: list[dict] = []

    def __call__(self, argv, **kwargs):
        self.calls.append({"argv": list(argv), **kwargs})
        if callable(self._on_spawn):
            self._on_spawn(argv, kwargs)
        return self

    def poll(self):
        return self.returncode

    def communicate(self, input=None, timeout=None):
        self.calls[-1]["stdin_input"] = input
        self.calls[-1]["communicate_timeout"] = timeout
        if self._timeout and not self.killed:
            raise subprocess.TimeoutExpired(cmd=self.calls[-1]["argv"], timeout=timeout or 1)
        self.returncode = self._final_rc
        return self._stdout, self._stderr

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode if self.returncode is not None else -9


def _run_grants_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout_buf, stderr_buf = StringIO(), StringIO()
    with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
        rc = rsi_grants.main(argv)
    return rc, stdout_buf.getvalue(), stderr_buf.getvalue()


def _bind_store_and_registry(store: Store, registry) -> None:
    research = SimpleNamespace(store=store, harness_registry=registry)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(research=research)))
    sources.bind_request(req)


def _setup_uploaded_doc(store: Store, owner: str, pdf_text: str) -> tuple[str, dict]:
    raw = _make_pdf_bytes(pdf_text)
    saved = sources.save_upload(store, owner, "report.pdf", raw)
    sha = saved["upload"]["sha256"]
    doc = {
        "source_id": f"upload:{sha}",
        "version": sha,
        "page_count": 1,
        "pages": [{"page": 1, "text": pdf_text}],
    }
    return sha, doc


# ---- 1. grants.py validation & scripts/rsi_grants.py CLI ----


def test_grants_validate_recipient_accepts_valid_harness_and_http_urls(tmp_path):
    store = Store(tmp_path / "store")
    store.save()
    version = "a" * 64

    valid_recipients = [
        "harness://builtin-agy",
        "harness://a",
        "harness://custom_agy-01",
        "harness://" + "a" * 64,
        "https://api.minimaxi.com/v1/chat/completions",
        "http://127.0.0.1:8080/v1/chat/completions",
    ]
    for recipient in valid_recipients:
        _, _, _, grant = grants.validate_grant_terms(
            owner="dev-admin",
            version=version,
            recipient=recipient,
            model="gemini-4-neon",
            preference_version="pref-v1",
            expires_at=FUTURE_EXPIRY,
            free=True,
        )
        assert grant["recipient"] == recipient

    assert grants.parse_harness_recipient("harness://builtin-agy") == "builtin-agy"


def test_grants_validate_recipient_rejects_malformed_uris():
    bad_recipients = (
        "harness://",
        "harness://../bad",
        "harness://a/b",
        "harness://builtin-agy/",
        "harness://builtin-agy?foo=1",
        "harness://builtin-agy#frag",
        "harness://user@builtin-agy",
        "harness://builtin-agy:8080",
        "harness://builtin agy",
        "harness://Builtin-Agy",
        "HARNESS://builtin-agy",
        "harness://-leading",
        "harness://_leading",
        "harness://" + "a" * 65,
        "ftp://example.com/v1",
        "file:///etc/passwd",
        "builtin-agy",
    )
    for bad_recipient in bad_recipients:
        with pytest.raises(StoreError, match="") as exc_info:
            grants.validate_grant_terms(
                owner="dev-admin",
                version="b" * 64,
                recipient=bad_recipient,
                model="gemini-4-neon",
                preference_version="pref-v1",
                expires_at=FUTURE_EXPIRY,
                free=True,
            )
        assert exc_info.value.code == "invalid_grant", bad_recipient
        assert exc_info.value.status == 422, bad_recipient


def test_rsi_grants_cli_lifecycle_with_harness_builtin_agy(tmp_path):
    root = tmp_path / "store"
    store = Store(root)
    store.save()
    version = "c" * 64

    for model_id in ("gemini-4-neon", "gemini-4-neon-high"):
        rc, stdout_text, _ = _run_grants_cli(
            [
                "grant",
                "--store-root",
                str(root),
                "--owner",
                "dev-admin",
                "--version",
                version,
                "--recipient",
                "harness://builtin-agy",
                "--model",
                model_id,
                "--preference-version",
                "pref-agy-1",
                "--expires-at",
                FUTURE_EXPIRY,
                "--free",
                "--json",
            ]
        )
        assert rc == 0
        payload = json.loads(stdout_text)
        assert payload["ok"] is True
        assert payload["grant"]["recipient"] == "harness://builtin-agy"
        assert payload["grant"]["model"] == model_id

    rc, stdout_text, _ = _run_grants_cli(["list", "--store-root", str(root), "--json"])
    assert rc == 0
    listed = json.loads(stdout_text)["items"]
    assert len(listed) == 1
    assert listed[0]["active"] is True
    assert listed[0]["grant"]["recipient"] == "harness://builtin-agy"
    assert listed[0]["grant"]["model"] == "gemini-4-neon-high"

    rc, stdout_text, _ = _run_grants_cli(
        [
            "revoke",
            "--store-root",
            str(root),
            "--owner",
            "dev-admin",
            "--version",
            version,
            "--reason",
            "done",
            "--json",
        ]
    )
    assert rc == 0
    assert json.loads(stdout_text)["grant"]["allowed"] is False


# ---- 2. sources.py::extract happy paths & variant resolution ----


def test_extract_agy_direct_json_and_fenced_wrapper_and_dispatch_order(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    sha, doc = _setup_uploaded_doc(store, "alice", "中证红利 PB 分位策略正文引文")

    profile = _agy_profile(str(agy_bin))
    _bind_store_and_registry(store, _FakeHarnessRegistry({"builtin-agy": profile}))

    # Ensure HTTP/MiniMax path is NEVER touched.
    async def forbidden_http(*_args, **_kwargs):
        raise AssertionError("HTTP lightweight model path must never be called for harness://")

    monkeypatch.setattr(news_center, "_resolve_lightweight_model", forbidden_http)
    monkeypatch.setattr(news_center, "_call_chat_json", forbidden_http)

    saved_grant = grants.grant_extraction(
        store,
        owner="alice",
        version=sha,
        recipient="harness://builtin-agy",
        model="gemini-4-neon",
        preference_version="pref-1",
        expires_at=FUTURE_EXPIRY,
        free=True,
    )["grant"]

    # Case 1: Direct JSON output + verify dispatch() runs strictly BEFORE subprocess spawn.
    events: list[str] = []
    expected_item = {
        "kind": "text",
        "page": 1,
        "locator": "第1节",
        "quote": "中证红利 PB 分位策略正文引文",
        "rule": "原文引文",
        "key": True,
    }
    observed_cwd_contents: list[list[str]] = []

    def on_spawn(_argv, kwargs):
        events.append("spawn")
        cwd = Path(kwargs["cwd"])
        assert cwd.is_dir()
        observed_cwd_contents.append(list(os.listdir(cwd)))

    fake_popen = _FakePopen(
        stdout=json.dumps({"items": [expected_item]}, ensure_ascii=False),
        on_spawn=on_spawn,
    )
    monkeypatch.setattr(sources.subprocess, "Popen", fake_popen)

    def dispatch():
        events.append("dispatch")

    items = sources.extract(store, "alice", doc, policy=saved_grant, dispatch=dispatch)
    assert items == [expected_item]
    assert events == ["dispatch", "spawn"]
    assert observed_cwd_contents == [[]]  # isolated empty temp directory

    call = fake_popen.calls[0]
    assert call["shell"] is False
    assert call["argv"] == [
        str(agy_bin),
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
        "--model",
        "gemini-4-neon-high",
    ]
    stdin_msg = json.loads(call["stdin_input"].strip())
    assert stdin_msg["event"] == "user"
    assert stdin_msg["message"]["role"] == "user"
    assert "中证红利 PB 分位策略正文引文" in stdin_msg["message"]["content"]
    assert "中证红利" not in " ".join(call["argv"])

    # Case 2: agy 1.6.4 stream-json NDJSON with nested {"event": "result", "result": {"status": "OK", "response": ...}}.
    stream_lines = "\n".join(
        [
            json.dumps({"event": "turn_start", "turn": 1}),
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "status": "OK",
                        "response": "以下是结构化提取结果：\n```json\n"
                        + json.dumps({"items": [expected_item]}, ensure_ascii=False)
                        + "\n```",
                        "error": "",
                    },
                },
                ensure_ascii=False,
            ),
        ]
    )
    fake_popen_wrapped = _FakePopen(stdout=stream_lines)
    monkeypatch.setattr(sources.subprocess, "Popen", fake_popen_wrapped)

    items_wrapped = sources.extract(store, "alice", doc, policy=saved_grant, dispatch=lambda: None)
    assert items_wrapped == [expected_item]

    # Case 3: nested {"event": "result", "result": {"status": "ERROR", "error": ...}} fails closed as extraction_failed.
    err_stream = json.dumps(
        {
            "event": "result",
            "result": {"status": "ERROR", "response": "", "error": "model quota exhausted"},
        },
        ensure_ascii=False,
    )
    monkeypatch.setattr(sources.subprocess, "Popen", _FakePopen(stdout=err_stream))
    with pytest.raises(StoreError) as exc_info:
        sources.extract(store, "alice", doc, policy=saved_grant, dispatch=lambda: None)
    assert exc_info.value.code == "extraction_failed"


def test_extract_agy_variant_resolution_with_and_without_variant_model_id(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    sha, doc = _setup_uploaded_doc(store, "alice", "红利风格择时周报核心条款")

    saved_grant = grants.grant_extraction(
        store,
        owner="alice",
        version=sha,
        recipient="harness://builtin-agy",
        model="gemini-4-neon-high",
        preference_version="pref-variant",
        expires_at=FUTURE_EXPIRY,
        limit=500,
        upper_bound=100,
        fixed_charge=20,
        failure_charge=5,
    )["grant"]

    ok_stdout = json.dumps(
        {
            "items": [
                {
                    "kind": "rule",
                    "page": 1,
                    "locator": "P1",
                    "quote": "红利风格择时周报核心条款",
                    "rule": "核心条款",
                    "key": True,
                }
            ]
        },
        ensure_ascii=False,
    )

    # Mode A: reasoning_levels without explicit variant model_id -> --model gemini-4-neon --effort high
    profile_effort = _agy_profile(
        str(agy_bin),
        model_entries=[
            {
                "id": "gemini-4-neon",
                "label": "Gemini Neon",
                "enabled": True,
                "default_reasoning_effort": "medium",
                "reasoning_levels": [
                    {"id": "low", "label": "Low"},
                    {"id": "medium", "label": "Medium"},
                    {"id": "high", "label": "High"},
                ],
            }
        ],
    )
    _bind_store_and_registry(store, _FakeHarnessRegistry({"builtin-agy": profile_effort}))
    popen_effort = _FakePopen(stdout=ok_stdout)
    monkeypatch.setattr(sources.subprocess, "Popen", popen_effort)

    paid_result = sources.extract(store, "alice", doc, policy=saved_grant, dispatch=lambda: None)
    assert isinstance(paid_result, dict) and paid_result["amount"] == 20
    assert len(paid_result["items"]) == 1
    assert popen_effort.calls[0]["argv"] == [
        str(agy_bin),
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
        "--model",
        "gemini-4-neon",
        "--effort",
        "high",
    ]

    # Mode B: reasoning_levels with explicit variant model_id (real agy 1.6.4 layout)
    profile_variant = _agy_profile(str(agy_bin))
    _bind_store_and_registry(store, _FakeHarnessRegistry({"builtin-agy": profile_variant}))
    popen_variant = _FakePopen(stdout=ok_stdout)
    monkeypatch.setattr(sources.subprocess, "Popen", popen_variant)

    paid_result_b = sources.extract(store, "alice", doc, policy=saved_grant, dispatch=lambda: None)
    assert isinstance(paid_result_b, dict) and paid_result_b["amount"] == 20
    assert popen_variant.calls[0]["argv"] == [
        str(agy_bin),
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
        "--model",
        "gemini-4-neon-high",
    ]


def test_extract_dispatch_abort_never_spawns_subprocess(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    sha, doc = _setup_uploaded_doc(store, "alice", "预算超限不启动子进程")
    _bind_store_and_registry(
        store, _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))})
    )

    saved_grant = grants.grant_extraction(
        store,
        owner="alice",
        version=sha,
        recipient="harness://builtin-agy",
        model="gemini-4-neon",
        preference_version="pref-1",
        expires_at=FUTURE_EXPIRY,
        free=True,
    )["grant"]

    spawn_mock = Mock(side_effect=AssertionError("subprocess must not spawn when dispatch fails"))
    monkeypatch.setattr(sources.subprocess, "Popen", spawn_mock)

    def fail_dispatch():
        raise StoreError("剩余额度不足", "budget_exceeded", 409)

    with pytest.raises(StoreError) as exc_info:
        sources.extract(store, "alice", doc, policy=saved_grant, dispatch=fail_dispatch)
    assert exc_info.value.code == "budget_exceeded"
    assert spawn_mock.call_count == 0


# ---- 3. Fail-closed checks (disabled, missing, binary absent, model mismatch, access denied) ----


def test_extract_agy_fail_closed_never_falls_back_to_minimax(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    sha, doc = _setup_uploaded_doc(store, "alice", "失败关闭安全校验")

    async def minimax_trap(_research):
        raise AssertionError("Must NEVER fall back to MiniMax / _resolve_lightweight_model!")

    monkeypatch.setattr(news_center, "_resolve_lightweight_model", minimax_trap)
    spawn_mock = Mock(side_effect=AssertionError("subprocess must never spawn on denied harness"))
    monkeypatch.setattr(sources.subprocess, "Popen", spawn_mock)

    def assert_denied(registry, recipient: str, model: str, *, expires_at: str = FUTURE_EXPIRY):
        _bind_store_and_registry(store, registry)
        grant = grants.grant_extraction(
            store,
            owner="alice",
            version=sha,
            recipient=recipient,
            model=model,
            preference_version="pref-fc",
            expires_at=FUTURE_EXPIRY,
            free=True,
        )["grant"]
        if expires_at != FUTURE_EXPIRY:
            grant["expires_at"] = expires_at
            path = grants.grants_file_path(store)
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw["alice"][f"upload:{sha}"][sha]["expires_at"] = expires_at
            path.write_text(json.dumps(raw), encoding="utf-8")

        dispatched = Mock()
        with pytest.raises(StoreError) as exc_info:
            sources.extract(store, "alice", doc, policy=grant, dispatch=dispatched)
        assert exc_info.value.code == "source_denied"
        assert exc_info.value.status == 403
        assert dispatched.call_count == 0

    # 1) Harness disabled
    assert_denied(
        _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin), enabled=False)}),
        "harness://builtin-agy",
        "gemini-4-neon",
    )
    # 2) Harness missing from registry
    assert_denied(
        _FakeHarnessRegistry({}),
        "harness://builtin-agy",
        "gemini-4-neon",
    )
    # 3) CLI binary missing on disk
    assert_denied(
        _FakeHarnessRegistry(
            {"builtin-agy": _agy_profile(str(tmp_path / "missing-agy-bin"), available=True)}
        ),
        "harness://builtin-agy",
        "gemini-4-neon",
    )
    # 4) Model mismatch (e.g. MiniMax granted against builtin-agy)
    assert_denied(
        _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}),
        "harness://builtin-agy",
        "MiniMax-M3.1-Flash",
    )
    # 5) Unsupported effort suffix
    assert_denied(
        _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}),
        "harness://builtin-agy",
        "gemini-4-neon-ultra",
    )
    # 6) Model explicitly hidden/disabled in harness profile
    hidden_profile = _agy_profile(
        str(agy_bin),
        model_entries=[
            {
                "id": "gemini-4-neon",
                "enabled": False,
                "reasoning_levels": [{"id": "high", "model_id": "gemini-4-neon-high"}],
            }
        ],
        hidden_models=["gemini-4-neon"],
    )
    assert_denied(
        _FakeHarnessRegistry({"builtin-agy": hidden_profile}),
        "harness://builtin-agy",
        "gemini-4-neon",
    )
    # 7) Non-CLI harness (e.g. desktop_app)
    assert_denied(
        _FakeHarnessRegistry(
            {
                "builtin-agy": _agy_profile(
                    str(agy_bin), kind="desktop_app", adapter_type="desktop_app"
                )
            }
        ),
        "harness://builtin-agy",
        "gemini-4-neon",
    )
    # 8) External harness access denied by policy
    assert_denied(
        _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}, allow_access=False),
        "harness://builtin-agy",
        "gemini-4-neon",
    )
    # 9) Expired grant
    assert_denied(
        _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}),
        "harness://builtin-agy",
        "gemini-4-neon",
        expires_at=PAST_EXPIRY,
    )
    assert spawn_mock.call_count == 0


def test_extract_agy_real_registry_disabled_or_policy_blocked(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    sha, doc = _setup_uploaded_doc(store, "alice", "真实注册表策略测试")
    real_registry = HarnessRegistryService(store.root)
    _bind_store_and_registry(store, real_registry)

    grant = grants.grant_extraction(
        store,
        owner="alice",
        version=sha,
        recipient="harness://builtin-agy",
        model="gemini-4-neon",
        preference_version="pref-real-reg",
        expires_at=FUTURE_EXPIRY,
        free=True,
    )["grant"]

    monkeypatch.setenv("RWB_EXTERNAL_HARNESS_DISABLED", "1")
    dispatched = Mock()
    with pytest.raises(StoreError) as exc_info:
        sources.extract(store, "alice", doc, policy=grant, dispatch=dispatched)
    assert exc_info.value.code == "source_denied"
    assert dispatched.call_count == 0


# ---- 4. Timeout, non-zero exit, redaction & failure_charge settlement ----


def test_extract_agy_timeout_and_nonzero_exit_settle_failure_charge(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")

    app = FastAPI()
    app.include_router(research_draft_routes.router)
    app.state.research = SimpleNamespace(
        store=store,
        harness_registry=_FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}),
        report_workflows=SimpleNamespace(
            catalog=SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
        ),
    )
    app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}

    @app.exception_handler(StoreError)
    async def handle_store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    raw_pdf = _make_pdf_bytes("Timeout and failure charge settlement report")
    sha = hashlib.sha256(raw_pdf).hexdigest()

    with TestClient(app) as client:
        up = client.post(
            f"{DRAFTS}/uploads",
            files={"file": ("settle.pdf", raw_pdf, "application/pdf")},
        )
        assert up.status_code == 201
        draft = client.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "测试超时与非零退出结算",
                "as_of": "2026-12-30",
                "request_id": "draft-settle",
            },
        ).json()

        grants.grant_extraction(
            store,
            owner="alice",
            version=sha,
            recipient="harness://builtin-agy",
            model="gemini-4-neon",
            preference_version="pref-paid",
            expires_at=FUTURE_EXPIRY,
            limit=500,
            upper_bound=100,
            fixed_charge=40,
            failure_charge=7,
        )

        # 1) Subprocess timeout -> extraction_failed -> settles failure_charge (7), reserved=0
        timeout_popen = _FakePopen(timeout=True)
        monkeypatch.setattr(sources.subprocess, "Popen", timeout_popen)
        monkeypatch.setattr(sources, "_terminate_subprocess_group", lambda proc: proc.kill())

        res_timeout = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 0,
                "request_id": "extract-timeout-1",
                "payload": {},
            },
        )
        assert res_timeout.status_code == 200
        assert res_timeout.json()["records"][-1]["result"]["status"] == "blocked"
        assert timeout_popen.killed is True

        audit_after_timeout = controls.audit(store, "alice")["budget"]
        assert audit_after_timeout["reserved"] == 0
        assert audit_after_timeout["charged"] == 7

        # 2) Non-zero exit with secret in stderr -> secret redacted in log + settles failure_charge (+7 = 14)
        logged_warnings: list[dict] = []
        orig_warning = sources.log.warning

        def capture_warning(event, **kwargs):
            logged_warnings.append({"event": event, **kwargs})
            return orig_warning(event, **kwargs)

        monkeypatch.setattr(sources.log, "warning", capture_warning)
        nonzero_popen = _FakePopen(
            stdout="",
            stderr="Auth error: Bearer super-secret-token-999999 sk-live-secret-abcdef12",
            returncode=1,
        )
        monkeypatch.setattr(sources.subprocess, "Popen", nonzero_popen)

        res_nonzero = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 1,
                "request_id": "extract-nonzero-2",
                "payload": {},
            },
        )
        assert res_nonzero.status_code == 200
        assert res_nonzero.json()["records"][-1]["result"]["status"] == "blocked"

        audit_after_nonzero = controls.audit(store, "alice")["budget"]
        assert audit_after_nonzero["reserved"] == 0
        assert audit_after_nonzero["charged"] == 14

        nonzero_logs = [w for w in logged_warnings if w["event"] == "rsi_harness_nonzero_exit"]
        assert nonzero_logs
        preview = nonzero_logs[-1]["stderr_preview"]
        assert "super-secret-token-999999" not in preview
        assert "sk-live-secret-abcdef12" not in preview
        assert "[REDACTED]" in preview

        # 3) Exit 0 with unparseable output -> extraction_unknown -> keeps upper_bound reserved (100)
        bad_json_popen = _FakePopen(stdout="not json at all", returncode=0)
        monkeypatch.setattr(sources.subprocess, "Popen", bad_json_popen)
        res_unknown = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 2,
                "request_id": "extract-unknown-3",
                "payload": {},
            },
        )
        assert res_unknown.status_code == 200
        audit_after_unknown = controls.audit(store, "alice")["budget"]
        assert audit_after_unknown["charged"] == 14
        assert audit_after_unknown["reserved"] == 100


# ---- 5. Full end-to-end RSI route flow with AGY harness + HTTP backward compatibility ----


def test_end_to_end_route_agy_extract_and_revoke_and_http_preserved(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")

    app = FastAPI()
    app.include_router(research_draft_routes.router)
    app.state.research = SimpleNamespace(
        store=store,
        harness_registry=_FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}),
        report_workflows=SimpleNamespace(
            catalog=SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
        ),
    )
    app.state.report_principal_resolver = lambda request: {"principal_id": "dev-admin"}

    @app.exception_handler(StoreError)
    async def handle_store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    raw_pdf = _make_pdf_bytes("Dividend timing strategy quote verified via AGY Neon")
    sha = hashlib.sha256(raw_pdf).hexdigest()

    with TestClient(app) as client:
        assert (
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("dividend.pdf", raw_pdf, "application/pdf")},
            ).status_code
            == 201
        )
        draft = client.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "端到端 AGY Neon 提取核验",
                "as_of": "2026-12-30",
                "request_id": "draft-e2e-agy",
            },
        ).json()

        # Grant via harness://builtin-agy
        grants.grant_extraction(
            store,
            owner="dev-admin",
            version=sha,
            recipient="harness://builtin-agy",
            model="gemini-4-neon",
            preference_version="pref-agy-e2e",
            expires_at=FUTURE_EXPIRY,
            free=True,
            require_upload=True,
        )

        wrapped_stdout = json.dumps(
            {
                "type": "result",
                "is_error": False,
                "result": json.dumps(
                    {
                        "items": [
                            {
                                "kind": "rule",
                                "page": 1,
                                "locator": "第1页",
                                "quote": "Dividend timing strategy quote verified via AGY Neon",
                                "rule": "红利择时核心引文",
                                "key": True,
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
            },
            ensure_ascii=False,
        )
        monkeypatch.setattr(sources.subprocess, "Popen", _FakePopen(stdout=wrapped_stdout))

        extracted = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 0,
                "request_id": "e2e-extract-agy",
                "payload": {},
            },
        )
        assert extracted.status_code == 200
        record = extracted.json()["records"][-1]
        assert record["result"]["method"] == "ai"
        assert len(record["result"]["items"]) == 1
        assert record["result"]["items"][0]["offset"] >= 0

        # Revoke isolates the AGY-extracted record
        grants.revoke_extraction(store, owner="dev-admin", version=sha, reason="completed")
        after_revoke = client.get(f"{DRAFTS}/{draft['id']}/rsi").json()
        assert after_revoke["isolated_count"] == 1

        # Existing HTTP path remains 100% preserved
        async def fake_resolve(_research):
            return ("https://mock.local/v1/chat/completions", "mock-http-model", "tok")

        async def fake_chat(*_args, **_kwargs):
            return {
                "items": [
                    {
                        "kind": "text",
                        "page": 1,
                        "locator": "P1",
                        "quote": "Dividend timing strategy quote verified via AGY Neon",
                        "rule": "HTTP 回归核验",
                        "key": True,
                    }
                ]
            }

        monkeypatch.setattr(news_center, "_resolve_lightweight_model", fake_resolve)
        monkeypatch.setattr(news_center, "_call_chat_json", fake_chat)

        grants.grant_extraction(
            store,
            owner="dev-admin",
            version=sha,
            recipient="https://mock.local/v1/chat/completions",
            model="mock-http-model",
            preference_version="pref-http",
            expires_at=FUTURE_EXPIRY,
            free=True,
        )
        http_extracted = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 1,
                "request_id": "e2e-extract-http",
                "payload": {},
            },
        )
        assert http_extracted.status_code == 200
        assert len(http_extracted.json()["records"][-1]["result"]["items"]) == 1


def test_parse_harness_json_output_handles_error_wrapper_and_ndjson():
    with pytest.raises(StoreError) as err_exc:
        sources._parse_harness_json_output(
            json.dumps({"type": "result", "is_error": True, "result": "quota exceeded"})
        )
    assert err_exc.value.code == "extraction_failed"

    ndjson = "\n".join(
        [
            json.dumps({"type": "thinking", "text": "reading"}),
            json.dumps({"type": "assistant", "text": '```json\n{"items": [{"page": 1}]}\n```'}),
        ]
    )
    assert sources._parse_harness_json_output(ndjson) == {"items": [{"page": 1}]}

    with pytest.raises(StoreError) as empty_exc:
        sources._parse_harness_json_output("")
    assert empty_exc.value.code == "extraction_unknown"
