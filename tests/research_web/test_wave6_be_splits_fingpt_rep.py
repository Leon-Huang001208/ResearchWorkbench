"""Wave 6 Track F regression & architectural guardrails for FinGPT and Report Workflow splits."""

from __future__ import annotations

import ast
import types
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.research_web.fingpt_harness import mcp_bridge, mentions
from app.research_web.report_workflows import draft_handoff, external_harness
from app.research_web.report_workflows.models import WorkflowError

REPO_ROOT = Path(__file__).resolve().parents[2]

SPLIT_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        "app/research_web/fingpt_harness/mentions.py",
        "app/research_web/fingpt_harness/mentions_parts",
        "mentions",
    ),
    (
        "app/research_web/fingpt_harness/mcp_bridge.py",
        "app/research_web/fingpt_harness/mcp_bridge_parts",
        "mcp_bridge",
    ),
    (
        "app/research_web/report_workflows/draft_handoff.py",
        "app/research_web/report_workflows/draft_handoff_parts",
        "draft_handoff",
    ),
    (
        "app/research_web/report_workflows/external_harness.py",
        "app/research_web/report_workflows/external_harness_parts",
        "external_harness",
    ),
)


def _line_count(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def test_all_four_facades_and_parts_are_under_1000_lines() -> None:
    for facade_rel, parts_rel, _mod_name in SPLIT_SPECS:
        facade_path = REPO_ROOT / facade_rel
        assert facade_path.is_file(), f"Missing facade: {facade_rel}"
        facade_lines = _line_count(facade_path)
        assert facade_lines < 1000, f"{facade_rel} has {facade_lines} lines (must be < 1000)"

        parts_dir = REPO_ROOT / parts_rel
        assert parts_dir.is_dir(), f"Missing parts directory: {parts_rel}"
        part_files = sorted(parts_dir.glob("*.py"))
        assert len(part_files) >= 3, f"{parts_rel} should contain modular parts"
        for py_file in part_files:
            lines = _line_count(py_file)
            assert lines < 1000, f"{py_file.relative_to(REPO_ROOT)} has {lines} lines (< 1000)"


def test_zero_reverse_imports_from_parts_to_parent_facade() -> None:
    for facade_rel, parts_rel, parent_name in SPLIT_SPECS:
        facade_dotted = facade_rel[:-3].replace("/", ".")
        parts_dir = REPO_ROOT / parts_rel
        for py_file in sorted(parts_dir.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            rel = py_file.relative_to(REPO_ROOT).as_posix()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert alias.name != facade_dotted and not alias.name.startswith(
                            f"{facade_dotted}."
                        ), f"Reverse import `{alias.name}` in {rel}:{node.lineno}"
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if node.level == 0:
                        assert mod != facade_dotted and not mod.startswith(
                            f"{facade_dotted}."
                        ), f"Reverse import `{mod}` in {rel}:{node.lineno}"
                    elif node.level == 2:
                        # Relative import from parent package: `from ..mentions import ...`
                        assert mod != parent_name and not mod.startswith(
                            f"{parent_name}."
                        ), f"Reverse relative import `..{mod}` in {rel}:{node.lineno}"
                        if not mod:
                            for alias in node.names:
                                assert (
                                    alias.name != parent_name
                                ), f"Reverse relative import `from .. import {parent_name}` in {rel}:{node.lineno}"
                elif isinstance(node, ast.Call):
                    func = node.func
                    is_dynamic = (
                        isinstance(func, ast.Attribute) and func.attr == "import_module"
                    ) or (isinstance(func, ast.Name) and func.id == "import_module")
                    if is_dynamic:
                        for arg in node.args:
                            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                                assert (
                                    parent_name not in arg.value
                                ), f"Dynamic reverse import `{arg.value}` in {rel}:{node.lineno}"


def test_facade_public_symbols_and_mcp_bridge_guards_preserved() -> None:
    for sym in (
        "MAX_MENTION_LIMIT",
        "DEFAULT_MENTION_LIMIT",
        "_FALLBACK_TICKERS",
        "_score_ticker_row",
        "pinyin_abbr",
        "search_tickers_for_mentions",
        "search_session_files_for_mentions",
        "search_mentions",
    ):
        assert hasattr(mentions, sym), f"mentions missing {sym}"

    for sym in (
        "HARNESS_PATH",
        "MCP_SERVER_NAME",
        "MCPToolError",
        "LocalMCPTokenRegistry",
        "TurnTokenRecord",
        "TurnMCPConfig",
        "HarnessMCPBridge",
        "FinGPTLibraryPicker",
        "create_local_mcp_harness_router",
        "extract_sources_from_tool_result",
        "set_observed_local_origin",
        "get_observed_local_origin",
        "validate_skill_asset_path",
        "router",
    ):
        assert hasattr(mcp_bridge, sym), f"mcp_bridge missing {sym}"

    for forbidden_attr in (
        "_BUSINESS_VALUE_ERROR_HINTS",
        "_resolve_business_error_hint",
        "_normalize_harness_business_args",
        "_infer_latest_cn_quarter_end",
        "_concise_tool_schema",
        "_build_fallback_guidance",
    ):
        assert not hasattr(mcp_bridge, forbidden_attr)

    for sym in (
        "collaboration_acl",
        "editor",
        "_HANDOFF_LOCK",
        "_save_ledger",
        "_build_handoff_docx_and_citations",
        "PrincipalContext",
        "DraftHandoffPayload",
        "resolve_request_principal",
        "preview_handoff_draft",
        "intake_handoff_draft",
        "lookup_handoff_drafts",
        "get_run_handoff",
        "preview_handoff_route",
        "intake_handoff_route",
        "lookup_handoff_route",
        "get_run_handoff_route",
    ):
        assert hasattr(draft_handoff, sym), f"draft_handoff missing {sym}"

    for sym in (
        "ExternalHarnessCoordinator",
        "compute_next_run",
        "default_period_label",
        "_atomic_write",
        "ALLOWED_ARTIFACT_EXTENSIONS",
        "INLINE_PREVIEW_EXTENSIONS",
        "MAX_ARTIFACT_BYTES",
    ):
        assert hasattr(external_harness, sym), f"external_harness missing {sym}"


def test_mentions_preserves_pr695_lake_cache_and_gb2312_l2_pinyin_tftx() -> None:
    # GB2312 Level-2 character `孚` in `天孚通信` must resolve via `@tftx`
    assert mentions.pinyin_abbr("天孚通信") == "tftx"

    calls: list[tuple[str, int]] = []

    class _FakeLocalReader:
        def search_lake_assets_cached(self, query: str, *, limit: int = 16) -> list[dict[str, Any]]:
            calls.append((query, limit))
            if query.lower() == "tftx":
                return [
                    {
                        "symbol": "300394.SZ",
                        "code": "300394",
                        "name": "天孚通信",
                        "exchange": "SZ",
                        "asset_type": "stock",
                        "pinyin_abbr": "tftx",
                    }
                ]
            return []

    fake_service = types.SimpleNamespace(
        local_reader=_FakeLocalReader(),
        asset_workspace=None,
        assets=None,
    )
    items = mentions.search_tickers_for_mentions("tftx", research_service=fake_service, limit=8)
    assert calls == [("tftx", 16)]
    assert items, "Expected @tftx to match 天孚通信 from cached lake assets"
    assert items[0]["symbol"] == "300394.SZ"
    assert items[0]["name"] == "天孚通信"
    assert items[0]["market"] == "CN"
    assert items[0]["asset_type"] == "stock"

    # Also verify _score_ticker_row directly scores `天孚通信` for `tftx`
    score = mentions._score_ticker_row(
        {"symbol": "300394.SZ", "code": "300394", "name": "天孚通信"},
        "tftx",
    )
    assert score >= 900


def test_mcp_bridge_monkeypatch_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RESEARCH_WEB_MCP_HARNESS_ORIGIN", raising=False)
    monkeypatch.delenv("RESEARCH_WEB_INTERNAL_URL", raising=False)
    monkeypatch.delenv("RWB_DEV_PREVIEW_WEB_PORT", raising=False)
    monkeypatch.delenv("RESEARCH_WEB_PORT", raising=False)
    monkeypatch.setattr(mcp_bridge, "_LOCAL_OBSERVED_ORIGIN", "http://127.0.0.1:18088")

    bridge = mcp_bridge.HarnessMCPBridge()
    assert bridge.resolve_endpoint_url() == "http://127.0.0.1:18088/mcp/harness"

    monkeypatch.setattr(mcp_bridge, "_LOCAL_OBSERVED_ORIGIN", None)
    assert bridge.resolve_endpoint_url() == "http://127.0.0.1:8088/mcp/harness"

    monkeypatch.setattr(
        "app.research_web.fingpt_harness.mcp_bridge.FinGPTLibraryPicker.search_reports",
        lambda self, query="", *, limit=20, request=None: {
            "items": [{"source_id": "run-1", "title": f"matched:{query}"}]
        },
    )
    res = mcp_bridge._search_local_report_library(
        types.SimpleNamespace(), {"query": "nvda", "limit": 5}
    )
    assert res["total"] == 1
    assert res["items"][0]["title"] == "matched:nvda"


def test_draft_handoff_lookup_batches_local_source_scans_no_n_plus_1(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Looking up N drafts per source_kind must load each local store at most ONCE (not N times)."""
    dossier_list_calls = 0
    obs_list_calls = 0
    strategy_list_calls = 0

    class _FakeDossiers:
        def list(self, *, include_archived: bool = False, limit: int = 200) -> dict[str, Any]:
            nonlocal dossier_list_calls
            dossier_list_calls += 1
            return {
                "items": [
                    {"id": f"dos-{i}", "owner_id": "alice", "revoked": False} for i in range(5)
                ]
            }

    class _FakeAssets:
        def list_observations(self) -> list[dict[str, Any]]:
            nonlocal obs_list_calls
            obs_list_calls += 1
            return [{"id": f"obs-{i}", "owner_id": "alice", "revoked": False} for i in range(5)]

    class _FakeStrategyStore:
        def __init__(self, _root: Path) -> None:
            pass

        def list(self) -> dict[str, Any]:
            nonlocal strategy_list_calls
            strategy_list_calls += 1
            return {
                "runs": [
                    {"id": f"strat-{i}", "owner_id": "alice", "revoked": False} for i in range(5)
                ]
            }

    from app.research_web.strategy_validation import storage as strategy_storage

    monkeypatch.setattr(strategy_storage, "StrategyStore", _FakeStrategyStore)

    catalog_root = tmp_path / "report-workflows"
    catalog_root.mkdir(parents=True, exist_ok=True)

    runs: dict[str, dict[str, Any]] = {}
    entries: dict[str, dict[str, Any]] = {}
    for kind, prefix in (("dossier", "dos"), ("observation", "obs"), ("strategy_run", "strat")):
        for i in range(5):
            run_id = f"run-{prefix}-{i}"
            req_id = f"req-{prefix}-{i}"
            src_id = f"{prefix}-{i}"
            key = draft_handoff._account_request_key("alice", req_id)
            handoff_meta = {
                "account_id": "alice",
                "request_id": req_id,
                "source_kind": kind,
                "source_run_id": src_id,
                "source_version": "v1",
                "workflow_id": "wf-1",
                "save_as_new": False,
                "payload_sha256": "a" * 64,
                "created_at": 1000.0 + i,
                "title": f"Draft {src_id}",
            }
            runs[run_id] = {
                "id": run_id,
                "workflow_id": "wf-1",
                "period_label": f"2026-01-0{i + 1}",
                "status": "editing",
                "finalization_status": "pending",
                "delivery_status": "pending",
                "source_handoff": handoff_meta,
                "source_citations": [],
            }
            entries[key] = {
                "ledger_key": key,
                "run_id": run_id,
                "account_id": "alice",
                "request_id": req_id,
                "source_kind": kind,
                "source_run_id": src_id,
                "source_version": "v1",
                "workflow_id": "wf-1",
                "save_as_new": False,
                "payload_sha256": "a" * 64,
                "created_at": 1000.0 + i,
            }

    fake_catalog = types.SimpleNamespace(
        root=catalog_root,
        data={"workflows": {"wf-1": {}}, "runs": runs},
        _exclusive=lambda: nullcontext(),
    )
    fake_runtime = types.SimpleNamespace(public_run=lambda row: dict(row))
    fake_service = types.SimpleNamespace(
        store=types.SimpleNamespace(root=tmp_path),
        dossiers=_FakeDossiers(),
        asset_workspace=_FakeAssets(),
    )
    fake_manager = types.SimpleNamespace(
        catalog=fake_catalog,
        runtime=fake_runtime,
        service=fake_service,
    )

    draft_handoff._save_ledger(fake_manager, {"schema_version": 1, "entries": entries})
    monkeypatch.setattr(draft_handoff, "_can_read_report", lambda *_a, **_kw: True)

    principal = draft_handoff.PrincipalContext(
        principal_id="alice",
        is_admin=True,
        is_primary=True,
        auth_source="local_resident",
    )
    result = draft_handoff.lookup_handoff_drafts(fake_manager, principal=principal, limit=50)

    assert result["count"] == 15
    assert dossier_list_calls == 1, f"Expected 1 batched dossier scan, got {dossier_list_calls}"
    assert obs_list_calls == 1, f"Expected 1 batched observation scan, got {obs_list_calls}"
    assert strategy_list_calls == 1, f"Expected 1 batched strategy scan, got {strategy_list_calls}"

    # Verify fail-closed behavior when a batched store load raises and require_exists=True
    class _BrokenDossiers:
        def list(self, **_kw: Any) -> dict[str, Any]:
            raise OSError("disk read failed")

    broken_manager = types.SimpleNamespace(
        service=types.SimpleNamespace(dossiers=_BrokenDossiers()),
    )
    broken_idx = draft_handoff._build_local_source_index(broken_manager, {"dossier"})
    with pytest.raises(WorkflowError) as exc_info:
        draft_handoff._check_local_source_record(
            broken_manager,
            principal=principal,
            source_kind="dossier",
            source_run_id="dos-0",
            require_exists=True,
            local_source_index=broken_idx,
        )
    assert exc_info.value.code == "handoff_source_unavailable"


def test_external_harness_atomic_write_monkeypatch_and_grouped_list_workflows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writes: list[tuple[Path, int]] = []

    def _spy_atomic_write(path: Path, data: bytes) -> None:
        writes.append((path, len(data)))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    monkeypatch.setattr(external_harness, "_atomic_write", _spy_atomic_write)

    now = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
    due_past = (now - timedelta(hours=1)).isoformat()
    due_future = (now + timedelta(hours=3)).isoformat()

    fake_catalog = types.SimpleNamespace(
        root=tmp_path,
        _exclusive=lambda: nullcontext(),
        data={
            "workflows": {
                "wf-due": {
                    "status": "enabled",
                    "display_name": "Due Weekly",
                    "current_version": None,
                    "draft_manifest": {"name": "Due Weekly", "blocks": [], "delivery": {}},
                    "schedule": {"kind": "weekly", "enabled": True, "next_run_at": due_past},
                },
                "wf-pending": {
                    "status": "enabled",
                    "display_name": "Pending Run",
                    "current_version": None,
                    "draft_manifest": {"name": "Pending Run", "blocks": [], "delivery": {}},
                    "schedule": {"kind": "weekly", "enabled": True, "next_run_at": due_future},
                },
                "wf-idle": {
                    "status": "enabled",
                    "display_name": "Idle Weekly",
                    "current_version": None,
                    "draft_manifest": {"name": "Idle Weekly", "blocks": [], "delivery": {}},
                    "schedule": {"kind": "weekly", "enabled": True, "next_run_at": due_future},
                },
            },
            "runs": {
                "r-1": {
                    "id": "r-1",
                    "workflow_id": "wf-pending",
                    "execution_mode": "external_harness",
                    "status": "dispatched",
                    "created_at": 100.0,
                }
            },
        },
    )
    coord = external_harness.ExternalHarnessCoordinator(None, fake_catalog, None)
    listed = coord.list_workflows(now=now)
    assert listed["total"] == 3
    assert listed["due_count"] == 2
    by_id = {item["workflow_id"]: item for item in listed["items"]}
    assert by_id["wf-due"]["due_reason"] == "schedule_due"
    assert by_id["wf-pending"]["due_reason"] == "dispatched_run_pending"
    assert by_id["wf-idle"]["is_due"] is False

    # Verify _atomic_write monkeypatch on external_harness facade is routed cleanly
    target_path = tmp_path / "probe.json"
    external_harness._atomic_write(target_path, b'{"ok":true}')
    assert writes == [(target_path, 11)]
