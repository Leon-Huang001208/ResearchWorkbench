"""FinGPT V3-M3 tests: DeepSeek Harness (dsh) reasoningEffort discovery/passthrough & delivery channel flag."""

from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import pytest
import yaml

from app.research_web.fingpt_harness.adapters.base import AdapterContext
from app.research_web.fingpt_harness.adapters.external_dsh import (
    ExternalDSHAdapter,
    _normalize_dsh_reasoning_effort,
    _resolve_dsh_profile_defaults,
    _write_model_patch_file,
)
from app.research_web.fingpt_harness.events import project_session_detail
from app.research_web.fingpt_harness.linkages import (
    FinGPTLinkageService,
    has_configured_delivery_channels,
)
from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
from app.research_web.fingpt_harness.workspace import SessionWorkspace, mode_permission_policy
from app.research_web.harness_registry.discovery import (
    _discover_dsh_models,
    _extract_dsh_cordis_models,
    clear_model_discovery_cache,
)
from app.research_web.harness_registry.store import HarnessRegistryService
from app.research_web.store import Store


def _make_script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{textwrap.dedent(body).lstrip()}", encoding="utf-8")
    path.chmod(0o755)
    return path


def _make_dsh_ctx(
    tmp_path: Path,
    *,
    model: str = "deepseek-flash",
    reasoning_effort: str = "",
    command: str = "",
    executable_path: str = "",
    args: list[str] | None = None,
    endpoint_url: str = "",
    transport: str = "cli",
) -> AdapterContext:
    session_root = tmp_path / "sess-v3m3"
    ws = SessionWorkspace("sess-v3m3", session_root)
    return AdapterContext(
        session_id="sess-v3m3",
        turn_id="turn-v3m3-001",
        harness_id="builtin-external-dsh",
        harness_name="DeepSeek Harness",
        adapter_type="external_dsh",
        model=model,
        reasoning_effort=reasoning_effort,
        mode="quick",
        prompt="测试推理档位透传",
        system_instructions="",
        workspace_dir=ws.root,
        policy=mode_permission_policy("quick"),
        command=command,
        executable_path=executable_path,
        args=list(args) if args is not None else ["--profile", "headless", "--json", "-"],
        model_flag="",
        endpoint_url=endpoint_url,
        transport=transport,
    )


# ---- 1. Discovery Layer: _extract_dsh_cordis_models & _discover_dsh_models ----


def test_extract_dsh_cordis_official_models_and_levels() -> None:
    entries = [
        {
            "id": "agent-default-model",
            "name": "@deepseek-ai/dsh-agent-default-model",
            "config": {
                "provider": "deepseek-official",
                "model": "deepseek-flash",
                "reasoningEffort": "low",
            },
        },
        {
            "id": "llm-deepseek",
            "name": "@deepseek-ai/dsh-llm-deepseek-api-key",
            "config": {
                "models": [
                    {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
                    {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro"},
                    {"id": "deepseek-official/deepseek-v4-pro", "name": "V4 Pro Official"},
                ]
            },
        },
    ]

    default_model, models, labels, default_effort, levels, default_reasoning = (
        _extract_dsh_cordis_models(entries)
    )
    assert default_model == "deepseek-flash"
    assert default_effort == "low"
    assert models == ["deepseek-flash", "deepseek-v4-pro", "deepseek-official/deepseek-v4-pro"]
    assert labels["deepseek-flash"] == "DeepSeek-V4.1-Flash"
    assert labels["deepseek-v4-pro"] == "DeepSeek-V4-Pro"

    expected_levels = [
        {"id": "off", "label": "Off"},
        {"id": "low", "label": "Low"},
        {"id": "high", "label": "High"},
        {"id": "max", "label": "Max"},
    ]
    for mid in ("deepseek-flash", "deepseek-v4-pro", "deepseek-official/deepseek-v4-pro"):
        assert levels[mid] == expected_levels
        assert all(item["id"] != "medium" for item in levels[mid])

    # Default model honors agent-default-model.config.reasoningEffort; others default to "high".
    assert default_reasoning["deepseek-flash"] == "low"
    assert default_reasoning["deepseek-v4-pro"] == "high"
    assert default_reasoning["deepseek-official/deepseek-v4-pro"] == "high"


def test_extract_dsh_cordis_thinking_disabled_restricts_to_off() -> None:
    entries = [
        {
            "id": "agent-default-model",
            "name": "@deepseek-ai/dsh-agent-default-model",
            "config": {
                "provider": "deepseek-official",
                "model": "deepseek-flash",
                "reasoningEffort": "high",
            },
        },
        {
            "id": "llm-deepseek",
            "name": "@deepseek-ai/dsh-llm-deepseek-api-key",
            "config": {
                "thinking": "disabled",
                "models": [
                    {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
                    {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro"},
                ],
            },
        },
    ]

    _def_m, _models, _labels, _def_e, levels, default_reasoning = _extract_dsh_cordis_models(
        entries
    )
    assert levels["deepseek-flash"] == [{"id": "off", "label": "Off"}]
    assert default_reasoning["deepseek-flash"] == "off"
    assert levels["deepseek-v4-pro"] == [{"id": "off", "label": "Off"}]
    assert default_reasoning["deepseek-v4-pro"] == "off"


def test_extract_dsh_cordis_explicit_reasoning_efforts_dict_list_and_false() -> None:
    entries = [
        {
            "id": "llm-pi-ai",
            "name": "@deepseek-ai/dsh-llm-pi-ai",
            "config": {
                "providers": {
                    "custom-prov": {
                        "reasoning": "medium",
                        "models": [
                            {
                                "id": "qwen-think",
                                "name": "Qwen Think",
                                "reasoningEfforts": {
                                    "high": "high",
                                    "off": None,
                                    "minimal": "min",
                                    "medium": "medium",
                                    "low": "low",
                                    "bogus": "ignored",
                                },
                            },
                            {
                                "id": "qwen-chat",
                                "name": "Qwen Chat",
                                "reasoningEfforts": False,
                            },
                            {
                                "id": "deepseek-flash",
                                "name": "Disabled Official Override",
                                "reasoningEfforts": False,
                            },
                        ],
                    }
                }
            },
        },
        {
            "id": "custom-list-plugin",
            "config": {
                "models": [
                    {
                        "id": "list-model",
                        "name": "List Model",
                        "reasoningEfforts": ["max", "low", "off"],
                        "defaultReasoningEffort": "low",
                    }
                ]
            },
        },
    ]

    _def_m, models, _labels, _def_e, levels, default_reasoning = _extract_dsh_cordis_models(entries)
    assert "custom-prov/qwen-think" in models
    assert "custom-prov/qwen-chat" in models
    assert "list-model" in models

    assert levels["custom-prov/qwen-think"] == [
        {"id": "off", "label": "Off"},
        {"id": "minimal", "label": "Minimal"},
        {"id": "low", "label": "Low"},
        {"id": "medium", "label": "Medium"},
        {"id": "high", "label": "High"},
    ]
    assert default_reasoning["custom-prov/qwen-think"] == "medium"

    assert levels["custom-prov/qwen-chat"] == []
    assert "custom-prov/qwen-chat" not in default_reasoning

    assert levels["custom-prov/deepseek-flash"] == []
    assert "custom-prov/deepseek-flash" not in default_reasoning

    assert levels["list-model"] == [
        {"id": "off", "label": "Off"},
        {"id": "low", "label": "Low"},
        {"id": "max", "label": "Max"},
    ]
    assert default_reasoning["list-model"] == "low"


def test_discover_dsh_models_from_profiles_without_dump_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DSH_HOME", raising=False)
    clear_model_discovery_cache()

    profiles_dir = tmp_path / ".dsh" / "profiles"
    (profiles_dir / "headless").mkdir(parents=True)
    (profiles_dir / "desktop").mkdir(parents=True)

    (profiles_dir / "headless" / "cordis.patch.yml").write_text(
        yaml.safe_dump(
            [
                {
                    "id": "agent-default-model",
                    "name": "@deepseek-ai/dsh-agent-default-model",
                    "config": {
                        "provider": "deepseek-official",
                        "model": "deepseek-flash",
                        "reasoningEffort": "low",
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    (profiles_dir / "desktop" / "cordis.patch.yml").write_text(
        yaml.safe_dump(
            [
                {
                    "id": "llm-deepseek",
                    "name": "@deepseek-ai/dsh-llm-deepseek-api-key",
                    "config": {
                        "models": [
                            {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
                            {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro"},
                        ]
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    # Secret-like files must never be parsed.
    (profiles_dir / "desktop" / "secret-models.yml").write_text(
        yaml.safe_dump([{"id": "x", "config": {"models": ["leaked-secret-model"]}}]),
        encoding="utf-8",
    )

    result = _discover_dsh_models(tmp_path, resolved_bin="")
    assert result["source"] == "dsh_profiles"
    assert result["default_model"] == "deepseek-flash"
    assert result["models"] == ["deepseek-flash", "deepseek-v4-pro"]
    assert "leaked-secret-model" not in result["models"]
    assert [lv["id"] for lv in result["model_reasoning_levels"]["deepseek-flash"]] == [
        "off",
        "low",
        "high",
        "max",
    ]
    assert [lv["id"] for lv in result["model_reasoning_levels"]["deepseek-v4-pro"]] == [
        "off",
        "low",
        "high",
        "max",
    ]
    assert result["model_default_reasoning"]["deepseek-flash"] == "low"
    assert result["model_default_reasoning"]["deepseek-v4-pro"] == "high"


def test_discover_dsh_models_from_dump_config_official_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("DSH_HOME", raising=False)
    clear_model_discovery_cache()

    fake_dsh = _make_script(
        tmp_path / "bin" / "dsh",
        """
        import sys
        if "--dump-config" in sys.argv:
            print("- id: agent-default-model")
            print("  name: '@deepseek-ai/dsh-agent-default-model'")
            print("  config:")
            print("    provider: deepseek-official")
            print("    model: deepseek-flash")
        else:
            print("0.3.0-rc.4")
        """,
    )
    result = _discover_dsh_models(tmp_path, resolved_bin=str(fake_dsh))
    assert result["source"] == "dsh_dump_config"
    assert result["default_model"] == "deepseek-flash"
    assert result["models"] == ["deepseek-flash"]
    assert [lv["id"] for lv in result["model_reasoning_levels"]["deepseek-flash"]] == [
        "off",
        "low",
        "high",
        "max",
    ]
    assert result["model_default_reasoning"]["deepseek-flash"] == "high"


# ---- 2. Store Resolution Layer ----


def test_harness_registry_store_resolves_dsh_reasoning_levels_and_efforts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("DSH_HOME", raising=False)
    clear_model_discovery_cache()

    profiles_dir = tmp_path / ".dsh" / "profiles" / "desktop"
    profiles_dir.mkdir(parents=True)
    (profiles_dir / "cordis.patch.yml").write_text(
        yaml.safe_dump(
            [
                {
                    "id": "llm-deepseek",
                    "name": "@deepseek-ai/dsh-llm-deepseek-api-key",
                    "config": {
                        "models": [
                            {"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
                            {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro"},
                        ]
                    },
                }
            ]
        ),
        encoding="utf-8",
    )

    fake_dsh = _make_script(
        tmp_path / "bin" / "dsh",
        """
        import sys
        if "--dump-config" in sys.argv:
            print("- id: agent-default-model")
            print("  config:")
            print("    provider: deepseek-official")
            print("    model: deepseek-flash")
        else:
            print("0.3.0-rc.4")
        """,
    )
    monkeypatch.setenv("PATH", f"{fake_dsh.parent}{os.pathsep}{os.environ.get('PATH', '')}")

    registry = HarnessRegistryService(tmp_path / "store")
    profile = registry.get_harness("builtin-external-dsh", enforce_access=False)
    by_id = {entry["id"]: entry for entry in profile["model_entries"]}
    assert "deepseek-flash" in by_id and "deepseek-v4-pro" in by_id
    assert [lv["id"] for lv in by_id["deepseek-flash"]["reasoning_levels"]] == [
        "off",
        "low",
        "high",
        "max",
    ]
    assert by_id["deepseek-flash"]["default_reasoning_effort"] == "high"
    assert [lv["id"] for lv in by_id["deepseek-v4-pro"]["reasoning_levels"]] == [
        "off",
        "low",
        "high",
        "max",
    ]

    spec_off = registry.resolve_for_fingpt(
        "builtin-external-dsh", model="deepseek-flash", reasoning_effort="off"
    )
    assert spec_off.model == "deepseek-flash"
    assert spec_off.reasoning_effort == "off"
    assert spec_off.model_flag == ""

    spec_low = registry.resolve_for_fingpt(
        "builtin-external-dsh", model="deepseek-flash", reasoning_effort="low"
    )
    assert spec_low.model == "deepseek-flash"
    assert spec_low.reasoning_effort == "low"
    assert spec_low.model_flag == ""

    # Legacy "none" normalizes to "off" rather than falling back to "high".
    spec_none = registry.resolve_for_fingpt(
        "builtin-external-dsh", model="deepseek-flash", reasoning_effort="none"
    )
    assert spec_none.reasoning_effort == "off"

    # Illegal "medium" for official DeepSeek model safely falls back to default "high".
    spec_med = registry.resolve_for_fingpt(
        "builtin-external-dsh", model="deepseek-flash", reasoning_effort="medium"
    )
    assert spec_med.reasoning_effort == "high"

    spec_max = registry.resolve_for_fingpt(
        "builtin-external-dsh", model="deepseek-v4-pro", reasoning_effort="max"
    )
    assert spec_max.model == "deepseek-v4-pro"
    assert spec_max.reasoning_effort == "max"


# ---- 3. Execution Layer: Patch YAML & Effort Sanitization ----


def test_write_model_patch_file_reasoning_effort_emission_and_sanitization(
    tmp_path: Path,
) -> None:
    # 1) Official model + valid effort ("low")
    ctx_low = _make_dsh_ctx(tmp_path, model="deepseek-flash", reasoning_effort="low")
    p_low = _write_model_patch_file(ctx_low)
    assert p_low is not None
    assert stat.S_IMODE(p_low.stat().st_mode) == 0o600
    doc_low = yaml.safe_load(p_low.read_text(encoding="utf-8"))
    assert doc_low == [
        {
            "id": "agent-default-model",
            "config": {"model": "deepseek-flash", "reasoningEffort": "low"},
        }
    ]
    p_low.unlink(missing_ok=True)

    # 2) Explicit "off" MUST be written (omitting falls back to "high" in dsh!)
    ctx_off = _make_dsh_ctx(tmp_path, model="deepseek-flash", reasoning_effort="off")
    p_off = _write_model_patch_file(ctx_off)
    assert p_off is not None
    doc_off = yaml.safe_load(p_off.read_text(encoding="utf-8"))
    assert doc_off[0]["config"]["reasoningEffort"] == "off"
    p_off.unlink(missing_ok=True)

    # 3) Legacy "none" maps to "off"
    ctx_none = _make_dsh_ctx(tmp_path, model="deepseek-v4-pro", reasoning_effort="none")
    p_none = _write_model_patch_file(ctx_none)
    assert p_none is not None
    doc_none = yaml.safe_load(p_none.read_text(encoding="utf-8"))
    assert doc_none[0]["config"]["reasoningEffort"] == "off"
    p_none.unlink(missing_ok=True)

    # 4) Official DeepSeek model rejects illegal "medium"
    ctx_med = _make_dsh_ctx(tmp_path, model="deepseek-flash", reasoning_effort="medium")
    p_med = _write_model_patch_file(ctx_med)
    assert p_med is not None
    doc_med = yaml.safe_load(p_med.read_text(encoding="utf-8"))
    assert doc_med[0]["config"] == {"model": "deepseek-flash"}
    p_med.unlink(missing_ok=True)

    # 5) Non-official custom provider/model accepts "medium"
    ctx_custom = _make_dsh_ctx(tmp_path, model="custom-prov/qwen-think", reasoning_effort="medium")
    p_custom = _write_model_patch_file(ctx_custom)
    assert p_custom is not None
    doc_custom = yaml.safe_load(p_custom.read_text(encoding="utf-8"))
    assert doc_custom[0]["config"] == {
        "provider": "custom-prov",
        "model": "qwen-think",
        "reasoningEffort": "medium",
    }
    p_custom.unlink(missing_ok=True)

    # 6) Effort-only with fallback_provider + fallback_model preserves profile config
    ctx_effort_only = _make_dsh_ctx(tmp_path, model="", reasoning_effort="max")
    p_eff = _write_model_patch_file(
        ctx_effort_only,
        fallback_provider="deepseek-official",
        fallback_model="deepseek-flash",
    )
    assert p_eff is not None
    doc_eff = yaml.safe_load(p_eff.read_text(encoding="utf-8"))
    assert doc_eff[0]["config"] == {
        "provider": "deepseek-official",
        "model": "deepseek-flash",
        "reasoningEffort": "max",
    }
    p_eff.unlink(missing_ok=True)

    # 7) Unsafe injection strings are rejected/ignored
    for bad in ("high\n  evil: true", "high; rm -rf /", "../off", "x" * 40, "ultra"):
        assert _normalize_dsh_reasoning_effort(bad, model_name="deepseek-flash") == ""
        ctx_bad = _make_dsh_ctx(tmp_path, model="", reasoning_effort=bad)
        assert _write_model_patch_file(ctx_bad) is None
        ctx_bad_with_model = _make_dsh_ctx(tmp_path, model="deepseek-flash", reasoning_effort=bad)
        p_safe = _write_model_patch_file(ctx_bad_with_model)
        assert p_safe is not None
        doc_safe = yaml.safe_load(p_safe.read_text(encoding="utf-8"))
        assert "reasoningEffort" not in doc_safe[0]["config"]
        p_safe.unlink(missing_ok=True)

    # 8) Empty model + empty effort -> None
    ctx_empty = _make_dsh_ctx(tmp_path, model="", reasoning_effort="")
    assert _write_model_patch_file(ctx_empty) is None


@pytest.mark.asyncio
async def test_external_dsh_stream_cli_passes_patch_with_reasoning_effort_and_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dsh_home = tmp_path / "dsh-home"
    headless_dir = dsh_home / "profiles" / "headless"
    headless_dir.mkdir(parents=True)
    (headless_dir / "cordis.patch.yml").write_text(
        yaml.safe_dump(
            [
                {
                    "id": "agent-default-model",
                    "name": "@deepseek-ai/dsh-agent-default-model",
                    "config": {
                        "provider": "deepseek-official",
                        "model": "deepseek-flash",
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("DSH_HOME", str(dsh_home))

    fake_dsh = _make_script(
        tmp_path / "bin" / "dsh",
        """
        import json, pathlib, sys
        _prompt = sys.stdin.read()
        patch_text = ""
        patch_file = ""
        if "--patch" in sys.argv:
            idx = sys.argv.index("--patch")
            patch_file = sys.argv[idx + 1]
            patch_text = pathlib.Path(patch_file).read_text(encoding="utf-8")
        print(json.dumps({"type": "final", "text": json.dumps({"patch_file": patch_file, "patch_text": patch_text})}), flush=True)
        """,
    )

    assert _resolve_dsh_profile_defaults(str(fake_dsh), "headless") == (
        "deepseek-official",
        "deepseek-flash",
    )

    adapter = ExternalDSHAdapter()

    # Case A: model + reasoning_effort="off"
    ctx_a = _make_dsh_ctx(
        tmp_path,
        model="deepseek-flash",
        reasoning_effort="off",
        command=str(fake_dsh),
        executable_path=str(fake_dsh),
    )
    events_a = [ev async for ev in adapter.stream_turn(ctx_a)]
    finals_a = [ev for ev in events_a if ev.kind == "answer_final"]
    assert len(finals_a) == 1
    report_a = json.loads(finals_a[0].data["text"])
    parsed_a = yaml.safe_load(report_a["patch_text"])
    assert parsed_a == [
        {
            "id": "agent-default-model",
            "config": {
                "provider": "deepseek-official",
                "model": "deepseek-flash",
                "reasoningEffort": "off",
            },
        }
    ]
    assert not Path(report_a["patch_file"]).exists()

    # Case B: empty model + reasoning_effort="max" (still triggers --patch!)
    ctx_b = _make_dsh_ctx(
        tmp_path,
        model="",
        reasoning_effort="max",
        command=str(fake_dsh),
        executable_path=str(fake_dsh),
    )
    events_b = [ev async for ev in adapter.stream_turn(ctx_b)]
    finals_b = [ev for ev in events_b if ev.kind == "answer_final"]
    assert len(finals_b) == 1
    report_b = json.loads(finals_b[0].data["text"])
    parsed_b = yaml.safe_load(report_b["patch_text"])
    assert parsed_b == [
        {
            "id": "agent-default-model",
            "config": {
                "provider": "deepseek-official",
                "model": "deepseek-flash",
                "reasoningEffort": "max",
            },
        }
    ]
    assert not Path(report_b["patch_file"]).exists()

    # Case C: defense-in-depth — even if caller passed default model_flag="--model",
    # headless dsh MUST still emit --patch YAML with reasoningEffort and NEVER pass `--model` in argv.
    ctx_c = _make_dsh_ctx(
        tmp_path,
        model="deepseek-flash",
        reasoning_effort="low",
        command=str(fake_dsh),
        executable_path=str(fake_dsh),
    )
    ctx_c.model_flag = "--model"
    argv_c, _ = adapter.build_command(ctx_c)
    assert "--model" not in argv_c
    events_c = [ev async for ev in adapter.stream_turn(ctx_c)]
    finals_c = [ev for ev in events_c if ev.kind == "answer_final"]
    assert len(finals_c) == 1
    report_c = json.loads(finals_c[0].data["text"])
    parsed_c = yaml.safe_load(report_c["patch_text"])
    assert parsed_c == [
        {
            "id": "agent-default-model",
            "config": {
                "provider": "deepseek-official",
                "model": "deepseek-flash",
                "reasoningEffort": "low",
            },
        }
    ]
    assert not Path(report_c["patch_file"]).exists()


@pytest.mark.asyncio
async def test_external_dsh_stream_cli_preserves_stdout_error_on_nonzero_exit(
    tmp_path: Path,
) -> None:
    """When dsh exits non-zero with empty stderr after emitting a structured stdout error, preserve it."""
    fake_err_dsh = _make_script(
        tmp_path / "bin" / "dsh",
        """
        import json, sys
        _ = sys.stdin.read()
        print(json.dumps({
            "type": "final",
            "sessionId": "session-dsh-err-1",
            "reason": {
                "kind": "error",
                "error": {"code": "MISSING_CREDENTIAL", "message": "DEEPSEEK_API_KEY not set"}
            },
            "text": ""
        }), flush=True)
        sys.exit(1)
        """,
    )
    adapter = ExternalDSHAdapter()
    ctx = _make_dsh_ctx(
        tmp_path,
        model="deepseek-flash",
        reasoning_effort="low",
        command=str(fake_err_dsh),
        executable_path=str(fake_err_dsh),
    )
    events = [ev async for ev in adapter.stream_turn(ctx)]
    errors = [ev for ev in events if ev.kind == "error"]
    assert len(errors) == 1
    assert errors[0].data["code"] == "cli_missing_credential"
    assert "MISSING_CREDENTIAL" in errors[0].data["message"]
    assert "未返回详细错误输出" not in errors[0].data["message"]
    assert any(
        ev.kind == "native_session" and ev.data["session_id"] == "session-dsh-err-1"
        for ev in events
    )


@pytest.mark.asyncio
async def test_external_dsh_stream_http_passes_valid_reasoning_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_bodies: list[dict[str, Any]] = []

    class _FakeResp:
        def __init__(self) -> None:
            self.status_code = 200
            self.headers = {"content-type": "application/json"}

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def aread(self) -> bytes:
            return json.dumps({"type": "final", "text": "ok"}).encode("utf-8")

    class _FakeClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        def stream(self, _method: str, _url: str, **kwargs: Any) -> _FakeResp:
            captured_bodies.append(dict(kwargs.get("json") or {}))
            return _FakeResp()

    monkeypatch.setattr(
        "app.research_web.fingpt_harness.adapters.external_dsh.httpx.AsyncClient",
        _FakeClient,
    )

    adapter = ExternalDSHAdapter()
    ctx_valid = _make_dsh_ctx(
        tmp_path,
        model="deepseek-flash",
        reasoning_effort="high",
        endpoint_url="http://127.0.0.1:9999/turn",
        transport="http",
    )
    _ = [ev async for ev in adapter.stream_turn(ctx_valid)]
    assert captured_bodies[-1]["reasoning_effort"] == "high"

    ctx_illegal = _make_dsh_ctx(
        tmp_path,
        model="deepseek-flash",
        reasoning_effort="medium",
        endpoint_url="http://127.0.0.1:9999/turn",
        transport="http",
    )
    _ = [ev async for ev in adapter.stream_turn(ctx_illegal)]
    assert "reasoning_effort" not in captured_bodies[-1]


# ---- 4. Session Inspector: has_configured_delivery_channels & Fallback ----


class _StubChannelStore:
    def __init__(self, items: list[dict[str, Any]] | None = None, *, boom: bool = False) -> None:
        self._items = list(items or [])
        self._boom = boom

    def list(self) -> dict[str, Any]:
        if self._boom:
            raise RuntimeError("channel store unavailable")
        return {"items": list(self._items)}


def test_has_configured_delivery_channels_and_session_detail_flag(tmp_path: Path) -> None:
    # 1) Unavailable / empty -> False
    assert has_configured_delivery_channels(None) is False
    assert has_configured_delivery_channels(SimpleNamespace(automations=None)) is False
    assert (
        has_configured_delivery_channels(
            SimpleNamespace(automations=SimpleNamespace(channels=_StubChannelStore([])))
        )
        is False
    )

    # 2) Only disabled or unconfigured channels -> False
    assert (
        has_configured_delivery_channels(
            SimpleNamespace(
                automations=SimpleNamespace(
                    channels=_StubChannelStore(
                        [
                            {"id": "c1", "name": "Disabled", "enabled": False, "configured": True},
                            {
                                "id": "c2",
                                "name": "Unconfigured",
                                "enabled": True,
                                "configured": False,
                            },
                        ]
                    )
                )
            )
        )
        is False
    )

    # 3) Configured & enabled via automations.channels -> True
    svc_auto = SimpleNamespace(
        automations=SimpleNamespace(
            channels=_StubChannelStore(
                [
                    {
                        "id": "c-ok",
                        "name": "飞书通知",
                        "kind": "feishu_app",
                        "enabled": True,
                        "configured": True,
                    }
                ]
            )
        )
    )
    assert has_configured_delivery_channels(svc_auto) is True

    # 4) Fallback to research_service.delivery_channels when automations is absent
    svc_fallback = SimpleNamespace(
        automations=None,
        delivery_channels=_StubChannelStore(
            [
                {
                    "id": "c-fb",
                    "name": "Webhook",
                    "kind": "webhook",
                    "enabled": True,
                    "configured": True,
                }
            ]
        ),
    )
    assert has_configured_delivery_channels(svc_fallback) is True
    targets = FinGPTLinkageService().list_targets(svc_fallback)
    assert len(targets["delivery_channels"]) == 1
    assert targets["delivery_channels"][0]["id"] == "c-fb"

    # 5) Failing store fails safely to False
    svc_boom = SimpleNamespace(
        automations=None,
        delivery_channels=_StubChannelStore(boom=True),
    )
    assert has_configured_delivery_channels(svc_boom) is False

    # 6) Orchestrator detail() projects has_configured_delivery_channels accurately
    store = Store(tmp_path / "rwb-home")
    orch_empty = FinGPTHarnessOrchestrator(
        store,
        research_service=SimpleNamespace(automations=None, delivery_channels=_StubChannelStore([])),
    )
    detail_empty = orch_empty.create_session(harness_id="builtin-external-dsh")
    assert detail_empty["has_configured_delivery_channels"] is False

    orch_ready = FinGPTHarnessOrchestrator(store, research_service=svc_fallback)
    detail_ready = orch_ready.detail(detail_empty["id"])
    assert detail_ready["has_configured_delivery_channels"] is True

    # 7) Direct project_session_detail default is False
    raw_proj = project_session_detail(
        {"id": "s1", "title": "T"},
        {"messages": [], "turns": [], "sources": [], "steps": [], "plan": []},
        [],
    )
    assert raw_proj["has_configured_delivery_channels"] is False
