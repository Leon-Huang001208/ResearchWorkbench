"""Unit & AST boundary tests for Phase 7 Batch 4C (L1 Deterministic vs L2 AI Common vs L3 Agent)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.research_web.model_credentials import resolve_runtime_credential_context

REPO_ROOT = Path(__file__).resolve().parents[2]

L1_DETERMINISTIC_TARGETS: tuple[str, ...] = (
    "app/research_web/local_store",
    "app/research_web/market_store",
    "app/research_web/event_timeline",
    "app/research_web/event_studies",
    "app/research_web/market_scoring",
    "app/research_web/strategy_validation",
    "app/research_web/portfolio_decisions",
    "app/research_web/quant_audit",
    "app/research_web/valuation.py",
    "app/research_web/pit_lake.py",
    "app/research_web/research_arithmetic.py",
    "app/research_web/research_calculations.py",
    "app/research_web/research_web_numeric.py",
)

FORBIDDEN_L3_MODULES: frozenset[str] = frozenset(
    {
        "app.research_web.client",
        "app.research_web.specialists",
        "app.research_web.qa_execution",
        "app.research_web.qa_model",
        "app.research_web.research_bots",
        "app.research_web.report_workflows",
        "app.research_web.research_quality_service",
    }
)


def _iter_l1_python_files() -> list[Path]:
    files: list[Path] = []
    for rel in L1_DETERMINISTIC_TARGETS:
        target = REPO_ROOT / rel
        if target.is_file():
            files.append(target)
        elif target.is_dir():
            files.extend(sorted(p for p in target.rglob("*.py") if "__pycache__" not in p.parts))
    return files


def _resolve_import_targets(py_file: Path) -> list[tuple[int, str]]:
    rel = py_file.relative_to(REPO_ROOT).with_suffix("").as_posix()
    parts = rel.split("/")
    if parts[-1] == "__init__":
        pkg_parts = parts[:-1]
    else:
        pkg_parts = parts[:-1]

    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                hits.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = pkg_parts[: max(0, len(pkg_parts) - (node.level - 1))]
                prefix = ".".join([*base, node.module]) if node.module else ".".join(base)
                if prefix:
                    hits.append((node.lineno, prefix))
                    for alias in node.names:
                        if alias.name != "*":
                            hits.append((node.lineno, f"{prefix}.{alias.name}"))
            elif node.module:
                hits.append((node.lineno, node.module))
                for alias in node.names:
                    if alias.name != "*":
                        hits.append((node.lineno, f"{node.module}.{alias.name}"))
    return hits


def test_l1_deterministic_modules_do_not_import_l3_agent_orchestration() -> None:
    files = _iter_l1_python_files()
    assert len(files) >= 30
    violations: list[str] = []
    for py_file in files:
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        for lineno, mod in _resolve_import_targets(py_file):
            if any(mod == bad or mod.startswith(f"{bad}.") for bad in FORBIDDEN_L3_MODULES):
                violations.append(f"{rel}:{lineno} -> {mod}")
    assert violations == [], f"L1->L3 boundary violations: {violations}"


def test_resolve_runtime_credential_context_unified_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.research_web import model_credentials

    root, backend = resolve_runtime_credential_context(tmp_path, env={})
    assert root == tmp_path
    assert backend is None

    captured: list[str] = []

    class _StubDockerStore:
        def __init__(self, home: str) -> None:
            captured.append(home)

    monkeypatch.setattr(model_credentials, "DockerModelStore", _StubDockerStore)
    staged_root, staged_backend = resolve_runtime_credential_context(
        tmp_path,
        env={"RWB_DSH_STAGED": "1", "RESEARCH_CREDENTIAL_HOME": "/run/rwb-secrets/private"},
    )
    assert staged_root == Path("/run/rwb-secrets")
    assert isinstance(staged_backend, _StubDockerStore)
    assert captured == ["/run/rwb-secrets/private"]

    with pytest.raises(ValueError, match="model_credential_binding_invalid"):
        resolve_runtime_credential_context(
            tmp_path,
            env={"RWB_DSH_STAGED": "1", "RESEARCH_CREDENTIAL_HOME": "/tmp/wrong"},
        )

    with pytest.raises(ValueError, match="model_credential_binding_invalid"):
        resolve_runtime_credential_context(
            tmp_path,
            env={"RWB_MODEL_BACKEND": "docker-encrypted"},
        )
