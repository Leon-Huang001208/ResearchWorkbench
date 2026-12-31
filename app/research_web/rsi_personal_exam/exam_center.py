"""Independent AI Blind Exam & Dynamic Evaluation Center.

Covers RSI-600 Q31, Q237-Q248, Q317-Q328, Q366:
- Question bank strictly separated into ``fixed_regression``, ``independent_unseen``,
  and ``future_forecast`` pools with ``source_cluster_id`` grouping and
  ``exposed_to_tuning`` anti-leakage retirement (Q245).
- ``grade_objective_exam`` (Q243): field-by-field deterministic recalculation with
  pre-registered tolerance that localizes the exact ``first_error_field``.
- ``run_blind_paired_eval`` (Q237/Q244/Q319/Q238/Q366): evaluates baseline and
  candidate on the exact same unexposed question set, anonymizes slot identities
  (``blind_slot_A`` / ``blind_slot_B``), compares accuracy, critical error count,
  and cost, and blocks promotion on any critical regression.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import sqlite3
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

DB_FILENAME = "rsi_personal_exam.sqlite3"

EXAM_POOLS: tuple[str, ...] = (
    "fixed_regression",
    "independent_unseen",
    "future_forecast",
)
TOLERANCE_MODES: tuple[str, ...] = ("abs", "rel")

_POOL_SET = frozenset(EXAM_POOLS)
_TOL_MODE_SET = frozenset(TOLERANCE_MODES)
_MAX_TITLE_LEN = 240
_MAX_PROMPT_LEN = 8000


class ExamCenterError(Exception):
    """Domain error for AI Blind Exam Center operations."""

    def __init__(self, message: str, code: str = "exam_center_error", status: int = 400) -> None:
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
        raise ExamCenterError(f"{field} 不能为空", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ExamCenterError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _clean_optional_str(value: Any, field: str, *, max_len: int = 1000) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ExamCenterError(f"{field} 必须为字符串", "invalid_field", 400)
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ExamCenterError(f"{field} 超过最大长度 {max_len}", "invalid_field", 400)
    return cleaned


def _is_real_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _normalize_expected_fields(raw_fields: Any) -> list[dict[str, Any]]:
    if isinstance(raw_fields, dict):
        entries = [
            {"name": key, "expected": val, "tolerance": 0.0, "tolerance_mode": "abs"}
            for key, val in raw_fields.items()
        ]
    elif isinstance(raw_fields, list):
        entries = raw_fields
    else:
        raise ExamCenterError(
            "expected_fields 必须为非空字段列表或映射", "invalid_expected_fields", 400
        )

    if not entries:
        raise ExamCenterError("expected_fields 不能为空", "invalid_expected_fields", 400)

    normalized: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            raise ExamCenterError("expected_fields 每项必须为对象", "invalid_expected_fields", 400)
        name = _require_str(item.get("name"), "expected_fields.name", max_len=128)
        if name in seen_names:
            raise ExamCenterError(f"重复的评分字段: {name}", "duplicate_field", 400)
        seen_names.add(name)
        if "expected" not in item:
            raise ExamCenterError(
                f"字段 {name} 缺少 expected 基准值", "invalid_expected_fields", 400
            )
        tol_raw = item.get("tolerance", 0.0)
        if not _is_real_number(tol_raw) or float(tol_raw) < 0.0:
            raise ExamCenterError(
                f"字段 {name} 的 tolerance 必须为非负有限数字", "invalid_tolerance", 400
            )
        tol_mode = str(item.get("tolerance_mode") or "abs").strip()
        if tol_mode not in _TOL_MODE_SET:
            raise ExamCenterError(
                f"字段 {name} 的 tolerance_mode 仅支持 abs 或 rel", "invalid_tolerance_mode", 400
            )
        spec = {
            "name": name,
            "expected": item["expected"],
            "tolerance": float(tol_raw),
            "tolerance_mode": tol_mode,
            "critical": bool(item.get("critical", False)),
        }
        try:
            _canonical_json(spec)
        except (TypeError, ValueError) as exc:
            raise ExamCenterError(
                f"字段 {name} 包含不可序列化的值", "invalid_expected_fields", 400
            ) from exc
        normalized.append(spec)
    return normalized


def _db_path(store: object) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise ExamCenterError("存储根目录未配置", "store_unconfigured", 500)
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
        CREATE TABLE IF NOT EXISTS exam_questions (
            question_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            pool TEXT NOT NULL,
            source_cluster_id TEXT NOT NULL,
            title TEXT NOT NULL,
            prompt TEXT NOT NULL,
            expected_fields_json TEXT NOT NULL,
            is_critical INTEGER NOT NULL DEFAULT 0,
            exposed_to_tuning INTEGER NOT NULL DEFAULT 0,
            exposed_at TEXT,
            exposed_reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_exam_questions_owner_pool
            ON exam_questions(owner, pool, exposed_to_tuning);
        CREATE INDEX IF NOT EXISTS idx_exam_questions_cluster
            ON exam_questions(owner, source_cluster_id);

        CREATE TABLE IF NOT EXISTS exam_blind_runs (
            run_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            pool TEXT NOT NULL,
            baseline_version TEXT NOT NULL,
            candidate_version TEXT NOT NULL,
            slot_mapping_json TEXT NOT NULL,
            included_question_ids_json TEXT NOT NULL,
            excluded_exposed_ids_json TEXT NOT NULL,
            cluster_ids_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            promotion_blocked INTEGER NOT NULL DEFAULT 0,
            promotion_block_reasons_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_exam_blind_runs_owner
            ON exam_blind_runs(owner, created_at DESC);
        """)
    return conn


def _serialize_question(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "question_id": str(row["question_id"]),
        "owner": str(row["owner"]),
        "pool": str(row["pool"]),
        "source_cluster_id": str(row["source_cluster_id"]),
        "title": str(row["title"]),
        "prompt": str(row["prompt"]),
        "expected_fields": json.loads(row["expected_fields_json"]),
        "is_critical": bool(row["is_critical"]),
        "exposed_to_tuning": bool(row["exposed_to_tuning"]),
        "exposed_at": row["exposed_at"],
        "exposed_reason": str(row["exposed_reason"]),
        "eligible_for_unseen": (
            str(row["pool"]) == "independent_unseen" and not bool(row["exposed_to_tuning"])
        ),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def create_exam_question(
    store: object,
    *,
    owner: str,
    pool: str,
    source_cluster_id: str,
    title: str,
    prompt: str,
    expected_fields: list[dict[str, Any]] | dict[str, Any],
    is_critical: bool = False,
    exposed_to_tuning: bool = False,
) -> dict[str, Any]:
    """Create a question in one of the three isolated exam pools."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_pool = _require_str(pool, "pool", max_len=64)
    if clean_pool not in _POOL_SET:
        raise ExamCenterError(
            f"无效的题库池: {clean_pool}，可选: {', '.join(EXAM_POOLS)}",
            "invalid_pool",
            400,
        )
    clean_cluster = _require_str(source_cluster_id, "source_cluster_id", max_len=128)
    clean_title = _require_str(title, "title", max_len=_MAX_TITLE_LEN)
    clean_prompt = _require_str(prompt, "prompt", max_len=_MAX_PROMPT_LEN)
    fields = _normalize_expected_fields(expected_fields)

    now = _utc_now_iso()
    question_id = f"exq_{uuid4().hex[:12]}"
    exposed_int = 1 if bool(exposed_to_tuning) else 0
    exposed_at = now if exposed_int else None
    exposed_reason = "created_as_exposed" if exposed_int else ""

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO exam_questions (
                        question_id, owner, pool, source_cluster_id, title, prompt,
                        expected_fields_json, is_critical, exposed_to_tuning,
                        exposed_at, exposed_reason, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        question_id,
                        clean_owner,
                        clean_pool,
                        clean_cluster,
                        clean_title,
                        clean_prompt,
                        _canonical_json(fields),
                        1 if bool(is_critical) else 0,
                        exposed_int,
                        exposed_at,
                        exposed_reason,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM exam_questions WHERE question_id = ? AND owner = ?",
                    (question_id, clean_owner),
                ).fetchone()
            logger.info(
                "exam_question_created",
                extra={
                    "owner": clean_owner,
                    "question_id": question_id,
                    "pool": clean_pool,
                    "cluster": clean_cluster,
                },
            )
            return _serialize_question(row)
        finally:
            conn.close()


def mark_question_exposed(
    store: object, *, owner: str, question_id: str, reason: str = "used_in_tuning"
) -> dict[str, Any]:
    """Mark a question as exposed to tuning, automatically retiring it from unseen scoring (Q245)."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_qid = _require_str(question_id, "question_id", max_len=64)
    clean_reason = _clean_optional_str(reason, "reason", max_len=500) or "used_in_tuning"

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            row = conn.execute(
                "SELECT * FROM exam_questions WHERE question_id = ? AND owner = ?",
                (clean_qid, clean_owner),
            ).fetchone()
            if row is None:
                raise ExamCenterError("考题不存在或无权访问", "question_not_found", 404)
            now = _utc_now_iso()
            with conn:
                conn.execute(
                    """
                    UPDATE exam_questions
                    SET exposed_to_tuning = 1,
                        exposed_at = COALESCE(exposed_at, ?),
                        exposed_reason = ?,
                        updated_at = ?
                    WHERE question_id = ? AND owner = ?
                    """,
                    (now, clean_reason, now, clean_qid, clean_owner),
                )
                updated = conn.execute(
                    "SELECT * FROM exam_questions WHERE question_id = ? AND owner = ?",
                    (clean_qid, clean_owner),
                ).fetchone()
            logger.info(
                "exam_question_marked_exposed",
                extra={"owner": clean_owner, "question_id": clean_qid},
            )
            return _serialize_question(updated)
        finally:
            conn.close()


def list_exam_questions(
    store: object,
    *,
    owner: str,
    pool: str | None = None,
    include_exposed: bool = True,
    source_cluster_id: str | None = None,
) -> list[dict[str, Any]]:
    """List exam questions for ``owner`` with optional pool, exposure, and cluster filters."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    if pool is not None and pool not in _POOL_SET:
        raise ExamCenterError(f"无效的题库池: {pool}", "invalid_pool", 400)

    conn = _open_db(store)
    try:
        sql = "SELECT * FROM exam_questions WHERE owner = ?"
        params: list[Any] = [clean_owner]
        if pool is not None:
            sql += " AND pool = ?"
            params.append(pool)
        if not include_exposed:
            sql += " AND exposed_to_tuning = 0"
        if source_cluster_id is not None and source_cluster_id.strip():
            sql += " AND source_cluster_id = ?"
            params.append(source_cluster_id.strip())
        sql += " ORDER BY created_at DESC"
        rows = conn.execute(sql, params).fetchall()
        return [_serialize_question(row) for row in rows]
    finally:
        conn.close()


def grade_objective_exam(
    question: dict[str, Any], candidate_answer: dict[str, Any]
) -> dict[str, Any]:
    """Deterministic field-by-field objective grading with exact ``first_error_field`` (Q243)."""
    if not isinstance(question, dict):
        raise ExamCenterError("question 必须为字典对象", "invalid_question", 400)
    if not isinstance(candidate_answer, dict):
        raise ExamCenterError("candidate_answer 必须为字典对象", "invalid_answer", 400)

    fields = _normalize_expected_fields(question.get("expected_fields"))
    question_is_critical = bool(question.get("is_critical", False))

    field_results: list[dict[str, Any]] = []
    matched_count = 0
    first_error_field: str | None = None
    first_error_detail: dict[str, Any] | None = None
    critical_field_failed = False

    for spec in fields:
        name = spec["name"]
        expected = spec["expected"]
        tol = float(spec["tolerance"])
        tol_mode = str(spec["tolerance_mode"])
        is_crit_field = bool(spec.get("critical", False))

        if name not in candidate_answer or candidate_answer[name] is None:
            detail = {
                "field": name,
                "matched": False,
                "expected": expected,
                "actual": None,
                "delta": None,
                "tolerance": tol,
                "tolerance_mode": tol_mode,
                "reason": "missing_field",
                "critical": is_crit_field,
            }
            field_results.append(detail)
            if first_error_field is None:
                first_error_field = name
                first_error_detail = detail
            if is_crit_field:
                critical_field_failed = True
            continue

        actual = candidate_answer[name]
        matched = False
        delta: float | None = None
        reason = "ok"

        if _is_real_number(expected):
            if not _is_real_number(actual):
                matched = False
                reason = "type_mismatch"
            else:
                exp_f = float(expected)
                act_f = float(actual)
                delta = abs(act_f - exp_f)
                allowed = abs(exp_f) * tol if (tol_mode == "rel" and exp_f != 0.0) else tol
                matched = delta <= allowed + 1e-12
                reason = "ok" if matched else "tolerance_exceeded"
        elif isinstance(expected, bool):
            matched = isinstance(actual, bool) and actual == expected
            reason = "ok" if matched else "value_mismatch"
        else:
            matched = actual == expected
            reason = "ok" if matched else "value_mismatch"

        detail = {
            "field": name,
            "matched": matched,
            "expected": expected,
            "actual": actual,
            "delta": round(delta, 8) if delta is not None else None,
            "tolerance": tol,
            "tolerance_mode": tol_mode,
            "reason": reason,
            "critical": is_crit_field,
        }
        field_results.append(detail)
        if matched:
            matched_count += 1
        else:
            if first_error_field is None:
                first_error_field = name
                first_error_detail = detail
            if is_crit_field:
                critical_field_failed = True

    passed = matched_count == len(fields)
    score = matched_count / len(fields) if fields else 0.0
    critical_error = (not passed) and (question_is_critical or critical_field_failed)

    return {
        "question_id": str(question.get("question_id") or ""),
        "source_cluster_id": str(question.get("source_cluster_id") or ""),
        "passed": passed,
        "score": round(score, 6),
        "matched_fields": matched_count,
        "total_fields": len(fields),
        "first_error_field": first_error_field,
        "first_error_detail": first_error_detail,
        "critical_error": critical_error,
        "field_results": field_results,
    }


def _normalize_submissions(submissions: Any) -> list[dict[str, Any]]:
    """Accept either list-of-paired-records or dict-of-maps submission payloads."""
    if isinstance(submissions, list):
        out: list[dict[str, Any]] = []
        seen_qids: set[str] = set()
        for item in submissions:
            if not isinstance(item, dict):
                raise ExamCenterError("submissions 每项必须为字典", "invalid_submissions", 400)
            qid = _require_str(item.get("question_id"), "submissions.question_id", max_len=64)
            if qid in seen_qids:
                raise ExamCenterError(f"重复提交考题 {qid}", "duplicate_submission", 400)
            seen_qids.add(qid)
            base_ans = item.get("baseline_answer")
            cand_ans = item.get("candidate_answer")
            if not isinstance(base_ans, dict) or not isinstance(cand_ans, dict):
                raise ExamCenterError(
                    f"考题 {qid} 必须同时提供 baseline_answer 和 candidate_answer 字典",
                    "invalid_submissions",
                    400,
                )
            base_cost = item.get("baseline_cost_usd", 0.0)
            cand_cost = item.get("candidate_cost_usd", 0.0)
            if not _is_real_number(base_cost) or float(base_cost) < 0:
                raise ExamCenterError("baseline_cost_usd 必须为非负数字", "invalid_cost", 400)
            if not _is_real_number(cand_cost) or float(cand_cost) < 0:
                raise ExamCenterError("candidate_cost_usd 必须为非负数字", "invalid_cost", 400)
            out.append(
                {
                    "question_id": qid,
                    "baseline_answer": base_ans,
                    "candidate_answer": cand_ans,
                    "baseline_cost_usd": float(base_cost),
                    "candidate_cost_usd": float(cand_cost),
                }
            )
        return out

    if isinstance(submissions, dict):
        base_map = submissions.get("baseline")
        cand_map = submissions.get("candidate")
        if not isinstance(base_map, dict) or not isinstance(cand_map, dict):
            raise ExamCenterError(
                "字典格式 submissions 需包含 baseline 与 candidate 映射",
                "invalid_submissions",
                400,
            )
        costs = submissions.get("costs") or {}
        base_costs = costs.get("baseline") if isinstance(costs, dict) else {}
        cand_costs = costs.get("candidate") if isinstance(costs, dict) else {}
        common_qids = sorted(set(base_map.keys()) & set(cand_map.keys()))
        return _normalize_submissions(
            [
                {
                    "question_id": qid,
                    "baseline_answer": base_map[qid],
                    "candidate_answer": cand_map[qid],
                    "baseline_cost_usd": (
                        base_costs.get(qid, 0.0) if isinstance(base_costs, dict) else 0.0
                    ),
                    "candidate_cost_usd": (
                        cand_costs.get(qid, 0.0) if isinstance(cand_costs, dict) else 0.0
                    ),
                }
                for qid in common_qids
            ]
        )

    raise ExamCenterError("submissions 必须为列表或字典", "invalid_submissions", 400)


def _summarize_version_grades(
    grades: list[dict[str, Any]], total_cost_usd: float
) -> dict[str, Any]:
    total = len(grades)
    passed_count = sum(1 for g in grades if g["passed"])
    critical_error_count = sum(1 for g in grades if g["critical_error"])
    accuracy = round(passed_count / total, 6) if total > 0 else None
    mean_field_score = (
        round(sum(float(g["score"]) for g in grades) / total, 6) if total > 0 else None
    )
    cluster_buckets: dict[str, list[dict[str, Any]]] = {}
    for g in grades:
        cluster_buckets.setdefault(g["source_cluster_id"], []).append(g)
    cluster_accuracy = {
        cid: round(sum(1 for item in rows if item["passed"]) / len(rows), 6)
        for cid, rows in sorted(cluster_buckets.items())
    }
    return {
        "total_questions": total,
        "passed_count": passed_count,
        "failed_count": total - passed_count,
        "accuracy": accuracy,
        "mean_field_score": mean_field_score,
        "critical_error_count": critical_error_count,
        "total_cost_usd": round(total_cost_usd, 6),
        "cluster_accuracy": cluster_accuracy,
    }


def run_blind_paired_eval(
    store: object,
    *,
    owner: str,
    baseline_version: str,
    candidate_version: str,
    submissions: list[dict[str, Any]] | dict[str, Any],
    pool: str = "independent_unseen",
    exclude_exposed: bool = True,
    max_per_cluster: int | None = None,
    seed: str | None = None,
) -> dict[str, Any]:
    """Run a blind paired evaluation on the exact same unexposed question set.

    - Q245: Automatically excludes questions marked ``exposed_to_tuning=True`` when
      evaluating ``independent_unseen`` (or whenever ``exclude_exposed=True``).
    - Q237/Q244/Q319: Anonymizes identities into ``blind_slot_A`` and ``blind_slot_B``.
    - Q238/Q366: Blocks promotion if any critical regression occurs or critical errors
      increase or accuracy regresses.
    """
    clean_owner = _require_str(owner, "owner", max_len=128)
    clean_baseline = _require_str(baseline_version, "baseline_version", max_len=128)
    clean_candidate = _require_str(candidate_version, "candidate_version", max_len=128)
    clean_pool = _require_str(pool, "pool", max_len=64)
    if clean_pool not in _POOL_SET:
        raise ExamCenterError(f"无效的题库池: {clean_pool}", "invalid_pool", 400)
    if max_per_cluster is not None and (
        type(max_per_cluster) is bool or not isinstance(max_per_cluster, int) or max_per_cluster < 1
    ):
        raise ExamCenterError("max_per_cluster 必须为正整数", "invalid_cluster_limit", 400)

    normalized_subs = _normalize_submissions(submissions)
    if not normalized_subs:
        raise ExamCenterError("submissions 不能为空", "empty_submissions", 400)

    # For independent_unseen, exposed questions are ALWAYS excluded (cannot be overridden).
    enforce_unexposed = True if clean_pool == "independent_unseen" else bool(exclude_exposed)

    lock = getattr(store, "write_lock", nullcontext())
    with lock:
        conn = _open_db(store)
        try:
            qids = [sub["question_id"] for sub in normalized_subs]
            placeholders = ",".join("?" for _ in qids)
            rows = conn.execute(
                f"SELECT * FROM exam_questions WHERE owner = ? AND question_id IN ({placeholders})",
                [clean_owner, *qids],
            ).fetchall()
            q_by_id = {str(r["question_id"]): _serialize_question(r) for r in rows}

            missing_qids = [qid for qid in qids if qid not in q_by_id]
            if missing_qids:
                raise ExamCenterError(
                    f"以下考题不存在或无权访问: {', '.join(missing_qids)}",
                    "question_not_found",
                    404,
                )

            included_subs: list[dict[str, Any]] = []
            excluded_exposed_ids: list[str] = []
            excluded_wrong_pool_ids: list[str] = []
            excluded_cluster_cap_ids: list[str] = []
            cluster_counts: dict[str, int] = {}

            for sub in normalized_subs:
                q = q_by_id[sub["question_id"]]
                if q["pool"] != clean_pool:
                    excluded_wrong_pool_ids.append(q["question_id"])
                    continue
                if enforce_unexposed and q["exposed_to_tuning"]:
                    excluded_exposed_ids.append(q["question_id"])
                    continue
                cid = q["source_cluster_id"]
                if max_per_cluster is not None and cluster_counts.get(cid, 0) >= max_per_cluster:
                    excluded_cluster_cap_ids.append(q["question_id"])
                    continue
                cluster_counts[cid] = cluster_counts.get(cid, 0) + 1
                included_subs.append(sub)

            baseline_grades: list[dict[str, Any]] = []
            candidate_grades: list[dict[str, Any]] = []
            baseline_cost = 0.0
            candidate_cost = 0.0
            regressions: list[dict[str, Any]] = []
            critical_regressions: list[dict[str, Any]] = []
            improvements: list[dict[str, Any]] = []
            item_comparisons: list[dict[str, Any]] = []

            for sub in included_subs:
                q = q_by_id[sub["question_id"]]
                b_grade = grade_objective_exam(q, sub["baseline_answer"])
                c_grade = grade_objective_exam(q, sub["candidate_answer"])
                baseline_grades.append(b_grade)
                candidate_grades.append(c_grade)
                baseline_cost += sub["baseline_cost_usd"]
                candidate_cost += sub["candidate_cost_usd"]

                regressed = b_grade["passed"] and not c_grade["passed"]
                improved = (not b_grade["passed"]) and c_grade["passed"]
                is_crit_reg = (regressed and (q["is_critical"] or c_grade["critical_error"])) or (
                    (not b_grade["critical_error"]) and c_grade["critical_error"]
                )

                comp = {
                    "question_id": q["question_id"],
                    "title": q["title"],
                    "source_cluster_id": q["source_cluster_id"],
                    "is_critical": q["is_critical"],
                    "baseline_passed": b_grade["passed"],
                    "candidate_passed": c_grade["passed"],
                    "baseline_first_error_field": b_grade["first_error_field"],
                    "candidate_first_error_field": c_grade["first_error_field"],
                    "regressed": regressed,
                    "critical_regression": is_crit_reg,
                    "improved": improved,
                }
                item_comparisons.append(comp)
                if regressed:
                    regressions.append(comp)
                if is_crit_reg:
                    critical_regressions.append(comp)
                if improved:
                    improvements.append(comp)

            baseline_summary = _summarize_version_grades(baseline_grades, baseline_cost)
            candidate_summary = _summarize_version_grades(candidate_grades, candidate_cost)

            run_id = f"exrun_{uuid4().hex[:12]}"
            seed_input = (
                seed if seed is not None else f"{run_id}:{clean_baseline}:{clean_candidate}"
            )
            swap = int(hashlib.sha256(seed_input.encode("utf-8")).hexdigest()[:8], 16) % 2 == 1
            if swap:
                slot_mapping = {
                    "blind_slot_A": clean_candidate,
                    "blind_slot_B": clean_baseline,
                }
                blind_slots = {
                    "blind_slot_A": {
                        "slot": "blind_slot_A",
                        **candidate_summary,
                    },
                    "blind_slot_B": {
                        "slot": "blind_slot_B",
                        **baseline_summary,
                    },
                }
            else:
                slot_mapping = {
                    "blind_slot_A": clean_baseline,
                    "blind_slot_B": clean_candidate,
                }
                blind_slots = {
                    "blind_slot_A": {
                        "slot": "blind_slot_A",
                        **baseline_summary,
                    },
                    "blind_slot_B": {
                        "slot": "blind_slot_B",
                        **candidate_summary,
                    },
                }

            block_reasons: list[str] = []
            if not included_subs:
                block_reasons.append("no_unexposed_questions")
            if critical_regressions:
                block_reasons.append("critical_regression_detected")
            if candidate_summary["critical_error_count"] > baseline_summary["critical_error_count"]:
                block_reasons.append("critical_error_count_increased")
            if (
                baseline_summary["accuracy"] is not None
                and candidate_summary["accuracy"] is not None
                and candidate_summary["accuracy"] < baseline_summary["accuracy"]
            ):
                block_reasons.append("accuracy_regressed")

            promotion_blocked = len(block_reasons) > 0
            accuracy_delta = (
                round(candidate_summary["accuracy"] - baseline_summary["accuracy"], 6)
                if (
                    baseline_summary["accuracy"] is not None
                    and candidate_summary["accuracy"] is not None
                )
                else None
            )
            cost_delta_usd = round(
                candidate_summary["total_cost_usd"] - baseline_summary["total_cost_usd"], 6
            )

            included_ids = [sub["question_id"] for sub in included_subs]
            cluster_ids = sorted(cluster_counts.keys())
            now = _utc_now_iso()

            result_payload = {
                "run_id": run_id,
                "owner": clean_owner,
                "pool": clean_pool,
                "baseline_version": clean_baseline,
                "candidate_version": clean_candidate,
                "included_question_ids": included_ids,
                "included_count": len(included_ids),
                "excluded_exposed_question_ids": excluded_exposed_ids,
                "excluded_exposed_count": len(excluded_exposed_ids),
                "excluded_wrong_pool_ids": excluded_wrong_pool_ids,
                "excluded_cluster_cap_ids": excluded_cluster_cap_ids,
                "cluster_ids": cluster_ids,
                "cluster_count": len(cluster_ids),
                "blind_slots": blind_slots,
                "metrics": {
                    "baseline": baseline_summary,
                    "candidate": candidate_summary,
                    "accuracy_delta": accuracy_delta,
                    "cost_delta_usd": cost_delta_usd,
                },
                "regressions": regressions,
                "critical_regressions": critical_regressions,
                "improvements": improvements,
                "promotion_blocked": promotion_blocked,
                "promotion_block_reasons": block_reasons,
                "item_comparisons": item_comparisons,
                "created_at": now,
            }

            with conn:
                conn.execute(
                    """
                    INSERT INTO exam_blind_runs (
                        run_id, owner, pool, baseline_version, candidate_version,
                        slot_mapping_json, included_question_ids_json,
                        excluded_exposed_ids_json, cluster_ids_json, result_json,
                        promotion_blocked, promotion_block_reasons_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        clean_owner,
                        clean_pool,
                        clean_baseline,
                        clean_candidate,
                        _canonical_json(slot_mapping),
                        _canonical_json(included_ids),
                        _canonical_json(excluded_exposed_ids),
                        _canonical_json(cluster_ids),
                        _canonical_json(result_payload),
                        1 if promotion_blocked else 0,
                        _canonical_json(block_reasons),
                        now,
                    ),
                )

            logger.info(
                "exam_blind_paired_eval_completed",
                extra={
                    "owner": clean_owner,
                    "run_id": run_id,
                    "included": len(included_ids),
                    "excluded_exposed": len(excluded_exposed_ids),
                    "promotion_blocked": promotion_blocked,
                },
            )
            return result_payload
        finally:
            conn.close()


def list_blind_eval_runs(store: object, *, owner: str, limit: int = 20) -> list[dict[str, Any]]:
    """List persisted blind paired evaluation runs for ``owner``."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    safe_limit = max(1, min(int(limit), 100))
    conn = _open_db(store)
    try:
        rows = conn.execute(
            """
            SELECT result_json FROM exam_blind_runs
            WHERE owner = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (clean_owner, safe_limit),
        ).fetchall()
        return [json.loads(row["result_json"]) for row in rows]
    finally:
        conn.close()


def get_exam_summary(store: object, *, owner: str) -> dict[str, Any]:
    """Return compact tenant-scoped KPI counts for the AI Blind Exam Center."""
    clean_owner = _require_str(owner, "owner", max_len=128)
    questions = list_exam_questions(store, owner=clean_owner, include_exposed=True)
    runs = list_blind_eval_runs(store, owner=clean_owner, limit=50)
    by_pool = {pool: 0 for pool in EXAM_POOLS}
    unseen_unexposed = 0
    exposed_count = 0
    clusters: set[str] = set()
    for q in questions:
        by_pool[q["pool"]] = by_pool.get(q["pool"], 0) + 1
        clusters.add(q["source_cluster_id"])
        if q["exposed_to_tuning"]:
            exposed_count += 1
        elif q["pool"] == "independent_unseen":
            unseen_unexposed += 1
    return {
        "total_questions": len(questions),
        "independent_unseen_unexposed": unseen_unexposed,
        "exposed_retired_count": exposed_count,
        "cluster_count": len(clusters),
        "by_pool": by_pool,
        "total_blind_runs": len(runs),
        "blocked_runs_count": sum(1 for r in runs if r.get("promotion_blocked")),
    }
