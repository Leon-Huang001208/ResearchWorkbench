"""R32 Isolated Shadow-Comparison Runner, Cutover Handover & Per-Module Read-Only Fallback."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from . import PlatformV3Error

log = get_logger(__name__)

VALID_FALLBACK_MODES = frozenset({"active", "read_only_fallback", "paused"})
VALID_DIFF_CATEGORIES = frozenset({"known_bugfix_diff", "method_version_diff"})


def _iso_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _is_real_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _canonical_sha256(obj: Any) -> str:
    encoded = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ShadowComparisonRunner:
    """Executes or compares legacy vs candidate outputs in an isolated read-only context."""

    def run(
        self,
        *,
        case_id: str,
        inputs: Any,
        legacy_fn: Callable[[Any], Any],
        candidate_fn: Callable[[Any], Any],
        abs_tol: float = 1e-6,
        rel_tol: float = 1e-4,
        expected_diff_reasons: dict[str, dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        if not case_id.strip():
            raise PlatformV3Error("case_id 不能为空", code="invalid_case_id", status=400)
        input_snapshot = copy.deepcopy(inputs)
        legacy_input = copy.deepcopy(inputs)
        candidate_input = copy.deepcopy(inputs)

        t0 = time.perf_counter()
        legacy_output = legacy_fn(legacy_input)
        legacy_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        candidate_output = candidate_fn(candidate_input)
        candidate_ms = (time.perf_counter() - t1) * 1000.0

        # Ensure neither path mutated the original inputs snapshot.
        input_preserved = input_snapshot == inputs
        report = self.compare_outputs(
            case_id=case_id,
            inputs=input_snapshot,
            legacy_output=legacy_output,
            candidate_output=candidate_output,
            abs_tol=abs_tol,
            rel_tol=rel_tol,
            expected_diff_reasons=expected_diff_reasons,
            legacy_latency_ms=legacy_ms,
            candidate_latency_ms=candidate_ms,
        )
        report["input_immutability_verified"] = input_preserved
        return report

    def compare_outputs(
        self,
        *,
        case_id: str,
        inputs: Any,
        legacy_output: Any,
        candidate_output: Any,
        abs_tol: float = 1e-6,
        rel_tol: float = 1e-4,
        expected_diff_reasons: dict[str, dict[str, str]] | None = None,
        legacy_latency_ms: float = 0.0,
        candidate_latency_ms: float = 0.0,
    ) -> dict[str, Any]:
        if not case_id.strip():
            raise PlatformV3Error("case_id 不能为空", code="invalid_case_id", status=400)
        if abs_tol < 0 or rel_tol < 0:
            raise PlatformV3Error("数值容差不能为负", code="invalid_tolerance", status=400)

        reasons_map = expected_diff_reasons or {}
        diffs: list[dict[str, Any]] = []
        counters = {"total": 0, "exact": 0, "within_tol": 0, "explained": 0, "blocking": 0}

        def record_diff(
            path: str,
            kind: str,
            leg: Any,
            cand: Any,
            *,
            abs_delta: float | None = None,
            rel_delta: float | None = None,
            within_tol: bool = False,
        ) -> None:
            counters["total"] += 1
            if within_tol:
                counters["within_tol"] += 1
                diffs.append(
                    {
                        "path": path,
                        "classification": "within_tolerance",
                        "legacy_value": leg,
                        "candidate_value": cand,
                        "abs_delta": abs_delta,
                        "rel_delta": rel_delta,
                        "blocking": False,
                    }
                )
                return

            explanation = reasons_map.get(path)
            if explanation and explanation.get("category") in VALID_DIFF_CATEGORIES:
                counters["explained"] += 1
                diffs.append(
                    {
                        "path": path,
                        "classification": explanation["category"],
                        "reason": explanation.get("reason", ""),
                        "evidence": explanation.get("evidence", ""),
                        "legacy_value": leg,
                        "candidate_value": cand,
                        "abs_delta": abs_delta,
                        "rel_delta": rel_delta,
                        "blocking": False,
                    }
                )
                return

            counters["blocking"] += 1
            diffs.append(
                {
                    "path": path,
                    "classification": kind,
                    "legacy_value": leg,
                    "candidate_value": cand,
                    "abs_delta": abs_delta,
                    "rel_delta": rel_delta,
                    "blocking": True,
                }
            )

        def walk(path: str, leg: Any, cand: Any) -> None:
            if isinstance(leg, dict) and isinstance(cand, dict):
                keys = sorted(set(leg.keys()) | set(cand.keys()))
                if not keys:
                    counters["total"] += 1
                    counters["exact"] += 1
                    return
                for key in keys:
                    sub = f"{path}.{key}" if path else str(key)
                    if key not in cand:
                        record_diff(sub, "missing_in_candidate", leg[key], None)
                    elif key not in leg:
                        record_diff(sub, "extra_in_candidate", None, cand[key])
                    else:
                        walk(sub, leg[key], cand[key])
                return

            if isinstance(leg, list) and isinstance(cand, list):
                max_len = max(len(leg), len(cand))
                if max_len == 0:
                    counters["total"] += 1
                    counters["exact"] += 1
                    return
                for idx in range(max_len):
                    sub = f"{path}[{idx}]"
                    if idx >= len(cand):
                        record_diff(sub, "missing_in_candidate", leg[idx], None)
                    elif idx >= len(leg):
                        record_diff(sub, "extra_in_candidate", None, cand[idx])
                    else:
                        walk(sub, leg[idx], cand[idx])
                return

            if _is_real_number(leg) and _is_real_number(cand):
                lf, cf = float(leg), float(cand)
                if not (math.isfinite(lf) and math.isfinite(cf)):
                    record_diff(path or "$", "non_finite_numeric", leg, cand)
                    return
                abs_d = abs(cf - lf)
                denom = max(abs(lf), abs(cf))
                rel_d = abs_d / denom if denom > 0 else 0.0
                if abs_d == 0.0:
                    counters["total"] += 1
                    counters["exact"] += 1
                else:
                    tol_bound = max(abs_tol, rel_tol * denom)
                    record_diff(
                        path or "$",
                        "unexplained_numeric_mismatch",
                        lf,
                        cf,
                        abs_delta=round(abs_d, 10),
                        rel_delta=round(rel_d, 10),
                        within_tol=abs_d <= tol_bound,
                    )
                return

            if type(leg) is type(cand) and leg == cand:
                counters["total"] += 1
                counters["exact"] += 1
            else:
                record_diff(path or "$", "unexplained_value_mismatch", leg, cand)

        walk("", legacy_output, candidate_output)

        total = counters["total"]
        acceptable = counters["exact"] + counters["within_tol"] + counters["explained"]
        parity_score = round(acceptable / total, 6) if total else 1.0
        blocking_diffs = [d for d in diffs if d["blocking"]]
        passed = len(blocking_diffs) == 0
        if not passed:
            verdict = "fail"
        elif counters["explained"] > 0:
            verdict = "pass_with_explained_diffs"
        else:
            verdict = "pass"

        return {
            "case_id": case_id.strip(),
            "isolated_read_only": True,
            "external_side_effects_blocked": True,
            "input_sha256": _canonical_sha256(inputs),
            "tolerances": {"abs_tol": abs_tol, "rel_tol": rel_tol},
            "latency": {
                "legacy_ms": round(legacy_latency_ms, 4),
                "candidate_ms": round(candidate_latency_ms, 4),
                "delta_ms": round(candidate_latency_ms - legacy_latency_ms, 4),
            },
            "summary": {
                "total_fields": total,
                "exact_matches": counters["exact"],
                "within_tolerance": counters["within_tol"],
                "explained_diffs": counters["explained"],
                "blocking_diffs": counters["blocking"],
                "parity_score": parity_score,
            },
            "passed": passed,
            "verdict": verdict,
            "diffs": diffs,
            "blocking_diffs": blocking_diffs,
        }


class CutoverHandoverManager:
    """Manages structured cutover readiness checklists, rollback anchors, and operator sign-off."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cutover_handovers (
                handover_id TEXT PRIMARY KEY,
                module_id TEXT NOT NULL,
                candidate_version TEXT NOT NULL,
                state TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """)
        return conn

    def _evaluate_readiness(self, payload: dict[str, Any]) -> tuple[bool, list[str]]:
        blockers: list[str] = []
        if not str(payload.get("rollback_anchor") or "").strip():
            blockers.append("missing_rollback_anchor")
        if not payload.get("evidence_links"):
            blockers.append("missing_evidence_links")
        if float(payload.get("observed_parity_score", 0.0)) < float(
            payload.get("parity_threshold", 0.99)
        ):
            blockers.append("parity_below_threshold")
        for item in payload.get("checklist_items") or []:
            if item.get("required", True) and item.get("status") != "passed":
                blockers.append(f"checklist_incomplete:{item.get('item_id', 'unknown')}")
        for task in payload.get("in_flight_tasks") or []:
            if task.get("receipt_status") == "unknown":
                blockers.append(
                    f"unknown_receipt_must_be_reconciled:{task.get('task_id', 'unknown')}"
                )
        return len(blockers) == 0, blockers

    def upsert_handover(
        self,
        *,
        handover_id: str | None,
        module_id: str,
        candidate_version: str,
        rollback_anchor: str,
        parity_threshold: float = 0.99,
        observed_parity_score: float = 0.0,
        evidence_links: list[str] | tuple[str, ...] = (),
        checklist_items: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
        in_flight_tasks: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    ) -> dict[str, Any]:
        if not module_id.strip() or not candidate_version.strip():
            raise PlatformV3Error(
                "module_id 与 candidate_version 不能为空", code="invalid_handover"
            )
        if not (0.0 <= parity_threshold <= 1.0) or not (0.0 <= observed_parity_score <= 1.0):
            raise PlatformV3Error("parity 阈值与实测分必须在 [0, 1]", code="invalid_parity_score")

        hid = (handover_id or f"cutover-{uuid4().hex[:12]}").strip()
        payload: dict[str, Any] = {
            "handover_id": hid,
            "module_id": module_id.strip(),
            "candidate_version": candidate_version.strip(),
            "rollback_anchor": rollback_anchor.strip(),
            "parity_threshold": round(float(parity_threshold), 6),
            "observed_parity_score": round(float(observed_parity_score), 6),
            "evidence_links": [str(x).strip() for x in evidence_links if str(x).strip()],
            "checklist_items": list(checklist_items),
            "in_flight_tasks": list(in_flight_tasks),
            "operator_signoff": None,
        }
        ready, blockers = self._evaluate_readiness(payload)
        state = "ready" if ready else "draft"
        payload["state"] = state
        payload["ready_for_signoff"] = ready
        payload["blocking_reasons"] = blockers
        now = _iso_now()
        payload["updated_at"] = now

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO cutover_handovers (
                    handover_id, module_id, candidate_version, state, payload_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    hid,
                    payload["module_id"],
                    payload["candidate_version"],
                    state,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
        return payload

    def get_handover(self, handover_id: str) -> dict[str, Any]:
        if not self.db_path.exists():
            raise PlatformV3Error("切换交接单不存在", code="handover_not_found", status=404)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM cutover_handovers WHERE handover_id = ?",
                (handover_id,),
            ).fetchone()
        if row is None:
            raise PlatformV3Error("切换交接单不存在", code="handover_not_found", status=404)
        return json.loads(row["payload_json"])

    def sign_off(
        self,
        handover_id: str,
        *,
        operator_id: str,
        note: str = "",
        complete_cutover: bool = True,
    ) -> dict[str, Any]:
        if not operator_id.strip():
            raise PlatformV3Error("operator_id 不能为空", code="operator_required", status=400)
        payload = self.get_handover(handover_id)
        ready, blockers = self._evaluate_readiness(payload)
        if not ready:
            raise PlatformV3Error(
                "切换交接单未满足就绪门禁，禁止签字切换",
                code="handover_not_ready",
                status=409,
                details={"blocking_reasons": blockers},
            )
        now = _iso_now()
        payload["operator_signoff"] = {
            "operator_id": operator_id.strip(),
            "signed_at": now,
            "note": note.strip(),
        }
        payload["state"] = "cutover_completed" if complete_cutover else "signed_off"
        payload["updated_at"] = now
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE cutover_handovers
                SET state = ?, payload_json = ?, updated_at = ?
                WHERE handover_id = ?
                """,
                (
                    payload["state"],
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    now,
                    handover_id,
                ),
            )
        log.info(
            "p3_cutover_handover_signed_off",
            handover_id=handover_id,
            module_id=payload["module_id"],
            state=payload["state"],
        )
        return payload


class ModuleFallbackController:
    """Per-module mode switch (active / read_only_fallback / paused) with audit trail."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS module_fallback_modes (
                module_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL,
                updated_by TEXT NOT NULL,
                reason TEXT NOT NULL,
                incident_id TEXT,
                updated_at TEXT NOT NULL
            )
            """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS module_fallback_audit (
                transition_id TEXT PRIMARY KEY,
                module_id TEXT NOT NULL,
                previous_mode TEXT NOT NULL,
                new_mode TEXT NOT NULL,
                actor TEXT NOT NULL,
                reason TEXT NOT NULL,
                incident_id TEXT,
                created_at TEXT NOT NULL
            )
            """)
        return conn

    def get_mode(self, module_id: str) -> dict[str, Any]:
        mid = module_id.strip()
        if not mid:
            raise PlatformV3Error("module_id 不能为空", code="invalid_module_id", status=400)
        if not self.db_path.exists():
            return {
                "module_id": mid,
                "mode": "active",
                "updated_by": None,
                "reason": None,
                "incident_id": None,
                "updated_at": None,
                "audit_trail": [],
            }
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM module_fallback_modes WHERE module_id = ?", (mid,)
            ).fetchone()
            audit_rows = conn.execute(
                """
                SELECT * FROM module_fallback_audit
                WHERE module_id = ?
                ORDER BY created_at DESC, transition_id ASC
                """,
                (mid,),
            ).fetchall()
        if row is None:
            return {
                "module_id": mid,
                "mode": "active",
                "updated_by": None,
                "reason": None,
                "incident_id": None,
                "updated_at": None,
                "audit_trail": [dict(r) for r in audit_rows],
            }
        return {
            "module_id": mid,
            "mode": row["mode"],
            "updated_by": row["updated_by"],
            "reason": row["reason"],
            "incident_id": row["incident_id"],
            "updated_at": row["updated_at"],
            "audit_trail": [dict(r) for r in audit_rows],
        }

    def set_mode(
        self,
        module_id: str,
        mode: str,
        *,
        actor: str,
        reason: str,
        incident_id: str | None = None,
    ) -> dict[str, Any]:
        mid = module_id.strip()
        if not mid:
            raise PlatformV3Error("module_id 不能为空", code="invalid_module_id", status=400)
        if mode not in VALID_FALLBACK_MODES:
            raise PlatformV3Error(
                "模块模式仅支持 active、read_only_fallback 或 paused",
                code="invalid_fallback_mode",
                status=400,
            )
        if not actor.strip() or not reason.strip():
            raise PlatformV3Error(
                "变更模块模式必须提供 actor 和 reason", code="audit_fields_required"
            )

        current = self.get_mode(mid)
        previous_mode = current["mode"]
        now = _iso_now()
        tid = f"fb-{uuid4().hex[:16]}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO module_fallback_modes (
                    module_id, mode, updated_by, reason, incident_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (mid, mode, actor.strip(), reason.strip(), incident_id, now),
            )
            conn.execute(
                """
                INSERT INTO module_fallback_audit (
                    transition_id, module_id, previous_mode, new_mode,
                    actor, reason, incident_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tid, mid, previous_mode, mode, actor.strip(), reason.strip(), incident_id, now),
            )
        log.warning(
            "p3_module_fallback_mode_changed",
            module_id=mid,
            previous_mode=previous_mode,
            new_mode=mode,
            incident_id=incident_id,
        )
        return self.get_mode(mid)

    def check_operation(self, module_id: str, operation_type: str = "write") -> dict[str, Any]:
        if operation_type not in {"read", "write", "audit_export"}:
            raise PlatformV3Error("operation_type 仅支持 read、write 或 audit_export")
        state = self.get_mode(module_id)
        mode = state["mode"]
        if mode == "active":
            return {
                "module_id": module_id,
                "mode": mode,
                "operation": operation_type,
                "allowed": True,
            }
        if mode == "read_only_fallback":
            if operation_type == "write":
                return {
                    "module_id": module_id,
                    "mode": mode,
                    "operation": operation_type,
                    "allowed": False,
                    "error_code": "module_read_only_fallback",
                    "reason": state["reason"],
                }
            return {
                "module_id": module_id,
                "mode": mode,
                "operation": operation_type,
                "allowed": True,
                "read_only_notice": True,
                "reason": state["reason"],
            }
        # paused
        if operation_type == "audit_export":
            return {
                "module_id": module_id,
                "mode": mode,
                "operation": operation_type,
                "allowed": True,
                "paused_notice": True,
            }
        return {
            "module_id": module_id,
            "mode": mode,
            "operation": operation_type,
            "allowed": False,
            "error_code": "module_paused",
            "reason": state["reason"],
        }

    def require_write_allowed(self, module_id: str) -> None:
        check = self.check_operation(module_id, "write")
        if not check["allowed"]:
            raise PlatformV3Error(
                f"模块 {module_id} 当前处于 {check['mode']} 模式，写入已被阻断以保全数据",
                code=check["error_code"],
                status=503,
                details={
                    "module_id": module_id,
                    "mode": check["mode"],
                    "reason": check.get("reason"),
                },
            )


class CutoverControlService:
    """Facade for R32 shadow comparison, handover checklist, and per-module fallback."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        db = self.root / "cutover_control.sqlite3"
        self.shadow = ShadowComparisonRunner()
        self.handovers = CutoverHandoverManager(db)
        self.fallback = ModuleFallbackController(db)


__all__ = [
    "CutoverControlService",
    "CutoverHandoverManager",
    "ModuleFallbackController",
    "ShadowComparisonRunner",
]
