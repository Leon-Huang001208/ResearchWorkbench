"""Personal Research Workflow Template Studio & 3-Stage Dry-Run Engine.

Covers RSI-600 Q377-Q392:
- Creates editable personal research workflow templates from natural language or
  structured definitions, explicitly separating ``fixed_rules``, ``per_run_inputs``,
  and ``open_ambiguities`` (Q377).
- ``dry_run_template`` (Q382): 3-stage deterministic dry-run
  (``schema_dependency_check`` -> ``boundary_simulation`` -> ``snapshot_replay``)
  returning explicit dependency errors, missing inputs, and estimated step cost
  WITHOUT executing any live side effects.
- Supports template version branching and selective diff comparison (Q383).
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
from collections.abc import Iterable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

DB_FILENAME = "rsi_personal_exam.sqlite3"

DRY_RUN_STAGES: tuple[str, ...] = (
    "schema_dependency_check",
    "boundary_simulation",
    "snapshot_replay",
)
INPUT_TYPES: tuple[str, ...] = ("string", "number", "integer", "boolean", "list", "date")
DIFF_SECTIONS: tuple[str, ...] = (
    "fixed_rules",
    "per_run_inputs",
    "open_ambiguities",
    "steps",
)

_INPUT_TYPE_SET = frozenset(INPUT_TYPES)
_DIFF_SECTION_SET = frozenset(DIFF_SECTIONS)
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z][A-Za-z0-9_]{0,63})\}")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STEP_PREFIX_RE = re.compile(r"^(?:\d+[\.\)、]|步骤\s*\d+[:：]?|[-*]\s*)")
_MAX_NAME_LEN = 200
_MAX_SPEC_LEN = 8000


class WorkflowTemplateError(Exception):
    """Domain error for Personal Research Workflow Template operations."""

    def __init__(
        self, message: str, code: str = "workflow_template_error", status: int = 400
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _require_str(value: Any, field: str, *, max_len: int = 256) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkflowTemplateError(f"{field} 不能为空", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise WorkflowTemplateError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _clean_optional_str(value: Any, field: str, *, max_len: int = 8000) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise WorkflowTemplateError(f"{field} 必须为字符串", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise WorkflowTemplateError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _is_real_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _clean_str_list(values: Iterable[Any] | None, field: str, *, max_items: int = 100) -> list[str]:
    if values is None:
        return []
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        raise WorkflowTemplateError(f"{field} 必须为字符串列表", "invalid_field", 400)
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            raise WorkflowTemplateError(f"{field} 每项必须为字符串", "invalid_field", 400)
        cleaned = raw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned[:500])
            if len(out) > max_items:
                raise WorkflowTemplateError(
                    f"{field} 项数超过上限 {max_items}", "invalid_field", 400
                )
    return out


def _normalize_per_run_inputs(raw_inputs: Any) -> list[dict[str, Any]]:
    if raw_inputs is None:
        return []
    if not isinstance(raw_inputs, list):
        raise WorkflowTemplateError("per_run_inputs 必须为输入定义列表", "invalid_inputs", 400)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_inputs:
        if isinstance(item, str):
            spec: dict[str, Any] = {"name": item, "type": "string", "required": True}
        elif isinstance(item, dict):
            spec = item
        else:
            raise WorkflowTemplateError(
                "per_run_inputs 每项必须为对象或字段名", "invalid_inputs", 400
            )
        name = _require_str(spec.get("name"), "per_run_inputs.name", max_len=64)
        if name in seen:
            raise WorkflowTemplateError(f"重复的输入参数定义: {name}", "duplicate_input", 400)
        seen.add(name)
        in_type = str(spec.get("type") or "string").strip()
        if in_type not in _INPUT_TYPE_SET:
            raise WorkflowTemplateError(
                f"输入 {name} 的类型 {in_type} 不支持，可选: {', '.join(INPUT_TYPES)}",
                "invalid_input_type",
                400,
            )
        entry: dict[str, Any] = {
            "name": name,
            "type": in_type,
            "required": bool(spec.get("required", True)),
            "description": _clean_optional_str(spec.get("description"), "description", max_len=300),
        }
        if "min" in spec and spec["min"] is not None:
            if not _is_real_number(spec["min"]):
                raise WorkflowTemplateError(f"输入 {name} 的 min 必须为数字", "invalid_bounds", 400)
            entry["min"] = float(spec["min"])
        if "max" in spec and spec["max"] is not None:
            if not _is_real_number(spec["max"]):
                raise WorkflowTemplateError(f"输入 {name} 的 max 必须为数字", "invalid_bounds", 400)
            entry["max"] = float(spec["max"])
        if "min" in entry and "max" in entry and entry["min"] > entry["max"]:
            raise WorkflowTemplateError(f"输入 {name} 的 min 不能大于 max", "invalid_bounds", 400)
        if "allowed" in spec and spec["allowed"] is not None:
            if not isinstance(spec["allowed"], list):
                raise WorkflowTemplateError(
                    f"输入 {name} 的 allowed 必须为列表", "invalid_bounds", 400
                )
            entry["allowed"] = list(spec["allowed"])
        out.append(entry)
    return out


def _normalize_steps(raw_steps: Any) -> list[dict[str, Any]]:
    if raw_steps is None:
        return []
    if not isinstance(raw_steps, list):
        raise WorkflowTemplateError("steps 必须为步骤列表", "invalid_steps", 400)
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_steps, start=1):
        if not isinstance(item, dict):
            raise WorkflowTemplateError("steps 每项必须为对象", "invalid_steps", 400)
        step_id = _clean_optional_str(item.get("step_id"), "step_id", max_len=64) or f"step_{idx}"
        title = _require_str(item.get("title"), f"steps[{idx}].title", max_len=240)
        depends_on = _clean_str_list(item.get("depends_on"), "depends_on", max_items=32)
        required_inputs = _clean_str_list(
            item.get("required_inputs"), "required_inputs", max_items=32
        )
        outputs = _clean_str_list(item.get("outputs"), "outputs", max_items=32)
        est_cost = item.get("estimated_cost_usd", 0.01)
        est_tokens = item.get("estimated_tokens", 800)
        if not _is_real_number(est_cost) or float(est_cost) < 0:
            raise WorkflowTemplateError(
                f"步骤 {step_id} 的 estimated_cost_usd 必须为非负数字", "invalid_cost", 400
            )
        if type(est_tokens) is bool or not isinstance(est_tokens, int) or est_tokens < 0:
            raise WorkflowTemplateError(
                f"步骤 {step_id} 的 estimated_tokens 必须为非负整数", "invalid_tokens", 400
            )
        out.append(
            {
                "step_id": step_id,
                "title": title,
                "depends_on": depends_on,
                "required_inputs": required_inputs,
                "outputs": outputs,
                "estimated_cost_usd": round(float(est_cost), 6),
                "estimated_tokens": est_tokens,
                "side_effect": bool(item.get("side_effect", False)),
            }
        )
    return out


def parse_natural_language_workflow(text: str) -> dict[str, Any]:
    """Deterministically parse a natural language workflow note into structured sections (Q377)."""
    spec_text = _require_str(text, "natural_language_spec", max_len=_MAX_SPEC_LEN)
    fixed_rules: list[str] = []
    open_ambiguities: list[str] = []
    input_names: list[str] = []
    steps: list[dict[str, Any]] = []

    for placeholder in _PLACEHOLDER_RE.findall(spec_text):
        if placeholder not in input_names:
            input_names.append(placeholder)

    lines = [line.strip() for line in re.split(r"[\r\n;；]+", spec_text) if line.strip()]
    prev_step_id: str | None = None
    for line in lines:
        lowered = line.lower()
        if any(tok in line for tok in ("?", "？", "待定", "待澄清", "是否")) or "tbd" in lowered:
            open_ambiguities.append(line)
            continue
        if any(tok in line for tok in ("必须", "严禁", "红线", "固定规则", "始终", "不得")) or any(
            tok in lowered for tok in ("must ", "never ", "always ")
        ):
            fixed_rules.append(line)
            continue

        cleaned_step = _STEP_PREFIX_RE.sub("", line).strip()
        if not cleaned_step:
            continue
        step_idx = len(steps) + 1
        step_id = f"step_{step_idx}"
        step_inputs = _PLACEHOLDER_RE.findall(cleaned_step)
        for name in step_inputs:
            if name not in input_names:
                input_names.append(name)
        has_side_effect = any(
            tok in cleaned_step for tok in ("发送", "推送", "下单", "写入外部", "通知")
        )
        steps.append(
            {
                "step_id": step_id,
                "title": cleaned_step[:240],
                "depends_on": [prev_step_id] if prev_step_id is not None else [],
                "required_inputs": list(dict.fromkeys(step_inputs)),
                "outputs": [f"{step_id}_output"],
                "estimated_cost_usd": 0.015,
                "estimated_tokens": 1000,
                "side_effect": has_side_effect,
            }
        )
        prev_step_id = step_id

    per_run_inputs = [
        {"name": name, "type": "string", "required": True, "description": "从自然语言占位符提取"}
        for name in input_names
    ]
    return {
        "fixed_rules": fixed_rules,
        "per_run_inputs": per_run_inputs,
        "open_ambiguities": open_ambiguities,
        "steps": steps,
    }


def _db_path(store: object) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise WorkflowTemplateError("存储根目录未配置", "store_unconfigured", 500)
    return Path(root) / DB_FILENAME


def _open_db(store: object) -> sqlite3.Connection:
    path = _db_path(store)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS workflow_templates (
            template_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            source_mode TEXT NOT NULL DEFAULT 'structured',
            natural_language_spec TEXT NOT NULL DEFAULT '',
            fixed_rules_json TEXT NOT NULL DEFAULT '[]',
            per_run_inputs_json TEXT NOT NULL DEFAULT '[]',
            open_ambiguities_json TEXT NOT NULL DEFAULT '[]',
            steps_json TEXT NOT NULL DEFAULT '[]',
            version INTEGER NOT NULL DEFAULT 1,
            branch_name TEXT NOT NULL DEFAULT 'main',
            parent_template_id TEXT,
            parent_version INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_workflow_templates_owner
            ON workflow_templates(owner, updated_at DESC);

        CREATE TABLE IF NOT EXISTS workflow_template_versions (
            version_id TEXT PRIMARY KEY,
            template_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            version INTEGER NOT NULL,
            branch_name TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            change_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_workflow_template_versions_tpl
            ON workflow_template_versions(owner, template_id, version);

        CREATE TABLE IF NOT EXISTS workflow_dry_runs (
            dry_run_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            template_id TEXT NOT NULL,
            template_version INTEGER NOT NULL,
            passed INTEGER NOT NULL DEFAULT 0,
            stages_json TEXT NOT NULL,
            estimated_total_cost_usd REAL NOT NULL DEFAULT 0.0,
            executed_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_workflow_dry_runs_owner
            ON workflow_dry_runs(owner, template_id, executed_at DESC);
        """)
    return conn


def _serialize_template(row: sqlite3.Row) -> dict[str, Any]:
    steps = json.loads(row["steps_json"])
    return {
        "template_id": str(row["template_id"]),
        "owner": str(row["owner"]),
        "name": str(row["name"]),
        "description": str(row["description"]),
        "source_mode": str(row["source_mode"]),
        "natural_language_spec": str(row["natural_language_spec"]),
        "fixed_rules": json.loads(row["fixed_rules_json"]),
        "per_run_inputs": json.loads(row["per_run_inputs_json"]),
        "open_ambiguities": json.loads(row["open_ambiguities_json"]),
        "steps": steps,
        "step_count": len(steps),
        "version": int(row["version"]),
        "branch_name": str(row["branch_name"]),
        "parent_template_id": row["parent_template_id"],
        "parent_version": row["parent_version"],
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def create_workflow_template(
    store: object,
    *,
    owner: str,
    name: str,
    description: str = "",
    natural_language_spec: str = "",
    fixed_rules: Iterable[str] | None = None,
    per_run_inputs: list[dict[str, Any] | str] | None = None,
    open_ambiguities: Iterable[str] | None = None,
    steps: list[dict[str, Any]] | None = None,
    branch_name: str = "main",
) -> dict[str, Any]:
    """Create a personal research workflow template from NL or structured specs."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_name = _require_str(name, "name", max_len=_MAX_NAME_LEN)
    clean_desc = _clean_optional_str(description, "description", max_len=2000)
    clean_nl = _clean_optional_str(
        natural_language_spec, "natural_language_spec", max_len=_MAX_SPEC_LEN
    )
    clean_branch = _require_str(branch_name, "branch_name", max_len=64)

    parsed = parse_natural_language_workflow(clean_nl) if clean_nl else None
    source_mode = "natural_language" if clean_nl else "structured"

    final_fixed = (
        _clean_str_list(fixed_rules, "fixed_rules")
        if fixed_rules is not None
        else (parsed["fixed_rules"] if parsed else [])
    )
    final_inputs = (
        _normalize_per_run_inputs(per_run_inputs)
        if per_run_inputs is not None
        else (parsed["per_run_inputs"] if parsed else [])
    )
    final_ambiguities = (
        _clean_str_list(open_ambiguities, "open_ambiguities")
        if open_ambiguities is not None
        else (parsed["open_ambiguities"] if parsed else [])
    )
    final_steps = (
        _normalize_steps(steps) if steps is not None else (parsed["steps"] if parsed else [])
    )

    now = _utc_now_iso()
    template_id = f"wft_{uuid4().hex[:12]}"
    version_id = f"wftv_{uuid4().hex[:12]}"

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO workflow_templates (
                        template_id, owner, name, description, source_mode,
                        natural_language_spec, fixed_rules_json, per_run_inputs_json,
                        open_ambiguities_json, steps_json, version, branch_name,
                        parent_template_id, parent_version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, NULL, NULL, ?, ?)
                    """,
                    (
                        template_id,
                        clean_owner,
                        clean_name,
                        clean_desc,
                        source_mode,
                        clean_nl,
                        _canonical_json(final_fixed),
                        _canonical_json(final_inputs),
                        _canonical_json(final_ambiguities),
                        _canonical_json(final_steps),
                        clean_branch,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM workflow_templates WHERE template_id = ? AND owner = ?",
                    (template_id, clean_owner),
                ).fetchone()
                serialized = _serialize_template(row)
                conn.execute(
                    """
                    INSERT INTO workflow_template_versions (
                        version_id, template_id, owner, version, branch_name,
                        snapshot_json, change_note, created_at
                    ) VALUES (?, ?, ?, 1, ?, ?, 'initial', ?)
                    """,
                    (
                        version_id,
                        template_id,
                        clean_owner,
                        clean_branch,
                        _canonical_json(serialized),
                        now,
                    ),
                )
            logger.info(
                "workflow_template_created",
                extra={"owner": clean_owner, "template_id": template_id, "mode": source_mode},
            )
            return serialized
        finally:
            conn.close()


def branch_workflow_template(
    store: object,
    *,
    owner: str,
    parent_template_id: str,
    branch_name: str,
    name: str | None = None,
    fixed_rules: Iterable[str] | None = None,
    per_run_inputs: list[dict[str, Any] | str] | None = None,
    open_ambiguities: Iterable[str] | None = None,
    steps: list[dict[str, Any]] | None = None,
    change_note: str = "",
) -> dict[str, Any]:
    """Create a branched version of an existing personal workflow template (Q383)."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_parent_id = _require_str(parent_template_id, "parent_template_id", max_len=64)
    clean_branch = _require_str(branch_name, "branch_name", max_len=64)
    clean_note = _clean_optional_str(change_note, "change_note", max_len=1000)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            parent_row = conn.execute(
                "SELECT * FROM workflow_templates WHERE template_id = ? AND owner = ?",
                (clean_parent_id, clean_owner),
            ).fetchone()
            if parent_row is None:
                raise WorkflowTemplateError("父流程模板不存在或无权访问", "template_not_found", 404)
            parent = _serialize_template(parent_row)

            new_name = (
                _require_str(name, "name", max_len=_MAX_NAME_LEN)
                if name is not None
                else f"{parent['name']} ({clean_branch})"
            )
            new_fixed = (
                _clean_str_list(fixed_rules, "fixed_rules")
                if fixed_rules is not None
                else parent["fixed_rules"]
            )
            new_inputs = (
                _normalize_per_run_inputs(per_run_inputs)
                if per_run_inputs is not None
                else parent["per_run_inputs"]
            )
            new_ambiguities = (
                _clean_str_list(open_ambiguities, "open_ambiguities")
                if open_ambiguities is not None
                else parent["open_ambiguities"]
            )
            new_steps = _normalize_steps(steps) if steps is not None else parent["steps"]

            now = _utc_now_iso()
            template_id = f"wft_{uuid4().hex[:12]}"
            version_id = f"wftv_{uuid4().hex[:12]}"

            with conn:
                conn.execute(
                    """
                    INSERT INTO workflow_templates (
                        template_id, owner, name, description, source_mode,
                        natural_language_spec, fixed_rules_json, per_run_inputs_json,
                        open_ambiguities_json, steps_json, version, branch_name,
                        parent_template_id, parent_version, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                    """,
                    (
                        template_id,
                        clean_owner,
                        new_name,
                        parent["description"],
                        parent["source_mode"],
                        parent["natural_language_spec"],
                        _canonical_json(new_fixed),
                        _canonical_json(new_inputs),
                        _canonical_json(new_ambiguities),
                        _canonical_json(new_steps),
                        clean_branch,
                        clean_parent_id,
                        int(parent["version"]),
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM workflow_templates WHERE template_id = ? AND owner = ?",
                    (template_id, clean_owner),
                ).fetchone()
                serialized = _serialize_template(row)
                conn.execute(
                    """
                    INSERT INTO workflow_template_versions (
                        version_id, template_id, owner, version, branch_name,
                        snapshot_json, change_note, created_at
                    ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                    """,
                    (
                        version_id,
                        template_id,
                        clean_owner,
                        clean_branch,
                        _canonical_json(serialized),
                        clean_note or f"branch from {clean_parent_id}@v{parent['version']}",
                        now,
                    ),
                )
            return serialized
        finally:
            conn.close()


def diff_workflow_templates(
    store: object,
    *,
    owner: str,
    base_template_id: str,
    target_template_id: str,
    sections: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Selective structural diff between two templates owned by ``owner`` (Q383)."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    base_id = _require_str(base_template_id, "base_template_id", max_len=64)
    target_id = _require_str(target_template_id, "target_template_id", max_len=64)
    selected = (
        list(DIFF_SECTIONS) if sections is None else [s.strip() for s in sections if s.strip()]
    )
    for sec in selected:
        if sec not in _DIFF_SECTION_SET:
            raise WorkflowTemplateError(
                f"不支持的对比段: {sec}，可选: {', '.join(DIFF_SECTIONS)}",
                "invalid_diff_section",
                400,
            )

    conn = _open_db(store)
    try:
        base_row = conn.execute(
            "SELECT * FROM workflow_templates WHERE template_id = ? AND owner = ?",
            (base_id, clean_owner),
        ).fetchone()
        target_row = conn.execute(
            "SELECT * FROM workflow_templates WHERE template_id = ? AND owner = ?",
            (target_id, clean_owner),
        ).fetchone()
        if base_row is None or target_row is None:
            raise WorkflowTemplateError("待对比模板不存在或无权访问", "template_not_found", 404)
        base = _serialize_template(base_row)
        target = _serialize_template(target_row)
    finally:
        conn.close()

    diff_by_section: dict[str, Any] = {}
    has_changes = False
    for sec in selected:
        if sec in {"fixed_rules", "open_ambiguities"}:
            b_set = list(base[sec])
            t_set = list(target[sec])
            added = [x for x in t_set if x not in b_set]
            removed = [x for x in b_set if x not in t_set]
            if added or removed:
                has_changes = True
            diff_by_section[sec] = {"added": added, "removed": removed}
        elif sec == "per_run_inputs":
            b_map = {item["name"]: item for item in base[sec]}
            t_map = {item["name"]: item for item in target[sec]}
            added = [t_map[k] for k in t_map if k not in b_map]
            removed = [b_map[k] for k in b_map if k not in t_map]
            modified = [
                {"name": k, "before": b_map[k], "after": t_map[k]}
                for k in b_map
                if k in t_map and b_map[k] != t_map[k]
            ]
            if added or removed or modified:
                has_changes = True
            diff_by_section[sec] = {"added": added, "removed": removed, "modified": modified}
        elif sec == "steps":
            b_map = {item["step_id"]: item for item in base[sec]}
            t_map = {item["step_id"]: item for item in target[sec]}
            added = [t_map[k] for k in t_map if k not in b_map]
            removed = [b_map[k] for k in b_map if k not in t_map]
            modified = [
                {"step_id": k, "before": b_map[k], "after": t_map[k]}
                for k in b_map
                if k in t_map and b_map[k] != t_map[k]
            ]
            if added or removed or modified:
                has_changes = True
            diff_by_section[sec] = {"added": added, "removed": removed, "modified": modified}

    return {
        "base_template_id": base_id,
        "target_template_id": target_id,
        "sections": selected,
        "has_changes": has_changes,
        "diff": diff_by_section,
    }


def _check_input_type(value: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str) and bool(value.strip())
    if expected_type == "number":
        return _is_real_number(value)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "list":
        return isinstance(value, list)
    if expected_type == "date":
        return isinstance(value, str) and bool(_DATE_RE.match(value.strip()))
    return False


def _topological_order(steps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Compute deterministic topological order and report missing/duplicate/cycle errors."""
    errors: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for step in steps:
        sid = step["step_id"]
        if sid in by_id:
            errors.append(f"重复的步骤标识: {sid}")
        else:
            by_id[sid] = step

    in_degree: dict[str, int] = {sid: 0 for sid in by_id}
    dependents: dict[str, list[str]] = {sid: [] for sid in by_id}
    for sid, step in by_id.items():
        for dep in step["depends_on"]:
            if dep == sid:
                errors.append(f"步骤 {sid} 存在自依赖")
                continue
            if dep not in by_id:
                errors.append(f"步骤 {sid} 依赖不存在的上游步骤 {dep}")
                continue
            dependents[dep].append(sid)
            in_degree[sid] += 1

    queue = [sid for sid in by_id if in_degree[sid] == 0]
    ordered: list[dict[str, Any]] = []
    while queue:
        current = queue.pop(0)
        ordered.append(by_id[current])
        for nxt in dependents[current]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if len(ordered) < len(by_id):
        cycle_nodes = sorted(sid for sid, deg in in_degree.items() if deg > 0)
        errors.append(f"检测到循环依赖: {', '.join(cycle_nodes)}")

    return ordered, errors


def dry_run_template(
    store: object,
    *,
    owner: str,
    template_id: str,
    sample_inputs: dict[str, Any] | None = None,
    snapshot_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute 3-stage deterministic dry-run without triggering live side effects (Q382).

    Stages:
    1. ``schema_dependency_check``: DAG validation, input schema & missing inputs.
    2. ``boundary_simulation``: input bounds/enum checks, side-effect suppression, cost estimate.
    3. ``snapshot_replay``: deterministic topological replay against frozen sample/snapshot inputs.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_tpl_id = _require_str(template_id, "template_id", max_len=64)
    inputs_dict = sample_inputs if sample_inputs is not None else {}
    if not isinstance(inputs_dict, dict):
        raise WorkflowTemplateError("sample_inputs 必须为字典对象", "invalid_sample_inputs", 400)
    snap_dict = snapshot_data if snapshot_data is not None else {}
    if not isinstance(snap_dict, dict):
        raise WorkflowTemplateError("snapshot_data 必须为字典对象", "invalid_snapshot_data", 400)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM workflow_templates WHERE template_id = ? AND owner = ?",
                (clean_tpl_id, clean_owner),
            ).fetchone()
            if row is None:
                raise WorkflowTemplateError("流程模板不存在或无权访问", "template_not_found", 404)
            template = _serialize_template(row)

            # Stage 1: schema_dependency_check
            ordered_steps, dep_errors = _topological_order(template["steps"])
            declared_inputs = {item["name"]: item for item in template["per_run_inputs"]}
            missing_inputs: list[str] = []
            type_errors: list[str] = []

            for name, spec in declared_inputs.items():
                if name not in inputs_dict or inputs_dict[name] is None:
                    if spec.get("required", True):
                        missing_inputs.append(name)
                    continue
                if not _check_input_type(inputs_dict[name], spec["type"]):
                    type_errors.append(f"输入 {name} 类型不匹配，期望 {spec['type']}")

            produced_outputs: set[str] = set()
            for step in ordered_steps:
                for req_in in step["required_inputs"]:
                    if req_in not in declared_inputs and req_in not in produced_outputs:
                        dep_errors.append(
                            f"步骤 {step['step_id']} 引用了未声明输入或未产出的依赖 {req_in}"
                        )
                produced_outputs.update(step["outputs"])

            stage1_passed = not dep_errors and not missing_inputs and not type_errors
            stage1 = {
                "stage": "schema_dependency_check",
                "passed": stage1_passed,
                "dependency_errors": dep_errors,
                "missing_inputs": missing_inputs,
                "type_errors": type_errors,
                "unresolved_ambiguities": list(template["open_ambiguities"]),
            }

            # Stage 2: boundary_simulation
            boundary_warnings: list[str] = []
            boundary_errors: list[str] = []
            suppressed_side_effects: list[str] = []

            for name, spec in declared_inputs.items():
                if name not in inputs_dict or inputs_dict[name] is None:
                    continue
                val = inputs_dict[name]
                if "min" in spec and _is_real_number(val) and float(val) < float(spec["min"]):
                    boundary_errors.append(f"输入 {name}={val} 低于下限 {spec['min']}")
                if "max" in spec and _is_real_number(val) and float(val) > float(spec["max"]):
                    boundary_errors.append(f"输入 {name}={val} 超过上限 {spec['max']}")
                if "allowed" in spec and val not in spec["allowed"]:
                    boundary_errors.append(f"输入 {name}={val!r} 不在允许列表 {spec['allowed']!r}")
                if isinstance(val, list) and len(val) == 0:
                    boundary_warnings.append(f"输入 {name} 为空列表，回放步骤可能产出空结果")

            step_costs: list[dict[str, Any]] = []
            total_cost = 0.0
            total_tokens = 0
            for step in template["steps"]:
                cost = float(step["estimated_cost_usd"])
                tokens = int(step["estimated_tokens"])
                total_cost += cost
                total_tokens += tokens
                if step.get("side_effect"):
                    suppressed_side_effects.append(step["step_id"])
                step_costs.append(
                    {
                        "step_id": step["step_id"],
                        "estimated_cost_usd": round(cost, 6),
                        "estimated_tokens": tokens,
                        "side_effect_suppressed": bool(step.get("side_effect")),
                    }
                )

            stage2_passed = len(boundary_errors) == 0
            stage2 = {
                "stage": "boundary_simulation",
                "passed": stage2_passed,
                "boundary_errors": boundary_errors,
                "boundary_warnings": boundary_warnings,
                "suppressed_side_effects": suppressed_side_effects,
                "estimated_total_cost_usd": round(total_cost, 6),
                "estimated_total_tokens": total_tokens,
                "step_costs": step_costs,
            }

            # Stage 3: snapshot_replay (strictly side-effect free)
            replay_trace: list[dict[str, Any]] = []
            can_replay = stage1_passed and stage2_passed
            for step in ordered_steps:
                bound = {k: inputs_dict[k] for k in step["required_inputs"] if k in inputs_dict}
                replay_trace.append(
                    {
                        "step_id": step["step_id"],
                        "title": step["title"],
                        "status": "replayed" if can_replay else "skipped_due_to_preflight_error",
                        "inputs_bound": bound,
                        "snapshot_keys_used": sorted(snap_dict.keys())[:16],
                        "estimated_cost_usd": step["estimated_cost_usd"],
                        "side_effect_suppressed": bool(step.get("side_effect")),
                    }
                )
            stage3_passed = can_replay and len(replay_trace) == len(template["steps"])
            stage3 = {
                "stage": "snapshot_replay",
                "passed": stage3_passed,
                "live_side_effects_executed": False,
                "replayed_steps": len(replay_trace) if can_replay else 0,
                "trace": replay_trace,
            }

            stages = [stage1, stage2, stage3]
            overall_passed = all(s["passed"] for s in stages)
            dry_run_id = f"wfdr_{uuid4().hex[:12]}"
            now = _utc_now_iso()

            with conn:
                conn.execute(
                    """
                    INSERT INTO workflow_dry_runs (
                        dry_run_id, owner, template_id, template_version,
                        passed, stages_json, estimated_total_cost_usd, executed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        dry_run_id,
                        clean_owner,
                        clean_tpl_id,
                        int(template["version"]),
                        1 if overall_passed else 0,
                        _canonical_json(stages),
                        round(total_cost, 6),
                        now,
                    ),
                )

            logger.info(
                "workflow_template_dry_run_completed",
                extra={
                    "owner": clean_owner,
                    "template_id": clean_tpl_id,
                    "passed": overall_passed,
                },
            )
            return {
                "dry_run_id": dry_run_id,
                "owner": clean_owner,
                "template_id": clean_tpl_id,
                "template_name": template["name"],
                "template_version": int(template["version"]),
                "passed": overall_passed,
                "live_side_effects_executed": False,
                "estimated_total_cost_usd": round(total_cost, 6),
                "estimated_total_tokens": total_tokens,
                "missing_inputs": missing_inputs,
                "dependency_errors": dep_errors,
                "stages": stages,
                "executed_at": now,
            }
        finally:
            conn.close()


def list_workflow_templates(store: object, *, owner: str) -> list[dict[str, Any]]:
    """List personal research workflow templates for ``owner``."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    conn = _open_db(store)
    try:
        rows = conn.execute(
            """
            SELECT * FROM workflow_templates
            WHERE owner = ?
            ORDER BY updated_at DESC
            """,
            (clean_owner,),
        ).fetchall()
        return [_serialize_template(row) for row in rows]
    finally:
        conn.close()


def list_dry_runs(
    store: object, *, owner: str, template_id: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    """List recent dry-run executions for ``owner``."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    safe_limit = max(1, min(int(limit), 100))
    conn = _open_db(store)
    try:
        sql = "SELECT * FROM workflow_dry_runs WHERE owner = ?"
        params: list[Any] = [clean_owner]
        if template_id is not None and template_id.strip():
            sql += " AND template_id = ?"
            params.append(template_id.strip())
        sql += " ORDER BY executed_at DESC LIMIT ?"
        params.append(safe_limit)
        rows = conn.execute(sql, params).fetchall()
        return [
            {
                "dry_run_id": str(row["dry_run_id"]),
                "owner": str(row["owner"]),
                "template_id": str(row["template_id"]),
                "template_version": int(row["template_version"]),
                "passed": bool(row["passed"]),
                "stages": json.loads(row["stages_json"]),
                "estimated_total_cost_usd": float(row["estimated_total_cost_usd"]),
                "live_side_effects_executed": False,
                "executed_at": str(row["executed_at"]),
            }
            for row in rows
        ]
    finally:
        conn.close()


def get_workflow_summary(store: object, *, owner: str) -> dict[str, Any]:
    """Return compact tenant-scoped KPI counts for the Workflow Template Studio."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    templates = list_workflow_templates(store, owner=clean_owner)
    dry_runs = list_dry_runs(store, owner=clean_owner, limit=50)
    return {
        "total_templates": len(templates),
        "branched_templates": sum(1 for t in templates if t.get("parent_template_id")),
        "total_open_ambiguities": sum(len(t.get("open_ambiguities") or []) for t in templates),
        "total_dry_runs": len(dry_runs),
        "passed_dry_runs": sum(1 for r in dry_runs if r["passed"]),
    }
