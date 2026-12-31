"""L2 Reusable Research Asset Registry & L3 Longitudinal Research Progress Evaluator.

Provides:
- Persistent SQLite (WAL mode) L2 asset registry at
  ``Path(store.root) / "rsi_evolution_registry.sqlite3"`` with strict ``owner``
  tenant isolation, provenance tracking, deduplication/idempotency, and adoption
  audit links.
- Automatic distillation of verified rules, factors, template presets, and risk
  guards from completed RSI draft records without fabricating provenance.
- Read-only L3 longitudinal progress metrics across an owner's RSI drafts and
  L2 registry, returning ``None`` whenever a rate denominator is zero.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
from collections.abc import Iterable
from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .strategy_templates import strategy_label

logger = logging.getLogger(__name__)

DB_FILENAME = "rsi_evolution_registry.sqlite3"

VALID_KINDS: tuple[str, ...] = ("rule", "factor", "template_preset", "risk_guard")
VALID_LIFECYCLES: tuple[str, ...] = ("candidate", "verified", "adopted", "retired")

_KIND_SET = frozenset(VALID_KINDS)
_LIFECYCLE_SET = frozenset(VALID_LIFECYCLES)
_LIFECYCLE_RANK: dict[str, int] = {
    "candidate": 1,
    "verified": 2,
    "adopted": 3,
    "retired": 4,
}
_MONTH_RE = re.compile(r"^([0-9]{4}-(?:0[1-9]|1[0-2]))")
_MAX_TITLE_LEN = 240
_MAX_SUMMARY_LEN = 4000
_MAX_NOTE_LEN = 1000
_MAX_LIMIT = 500


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require_non_empty_str(value: Any, field: str, *, max_len: int = 256) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ValueError(f"{field} exceeds maximum length of {max_len}")
    return cleaned


def _clean_optional_str(value: Any, field: str, *, max_len: int = 1000) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ValueError(f"{field} exceeds maximum length of {max_len}")
    return cleaned


def _clean_str_list(values: Iterable[Any] | None, field: str, *, max_items: int = 100) -> list[str]:
    if values is None:
        return []
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        raise TypeError(f"{field} must be a list of strings")
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if not isinstance(raw, str):
            raise TypeError(f"{field} entries must be strings")
        cleaned = raw.strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        out.append(cleaned)
        if len(out) > max_items:
            raise ValueError(f"{field} exceeds maximum of {max_items} items")
    return out


def _clean_parameters(parameters: Any) -> dict[str, Any]:
    if parameters is None:
        return {}
    if not isinstance(parameters, dict):
        raise TypeError("parameters must be a dict")
    try:
        encoded = _canonical_json(parameters)
    except (TypeError, ValueError) as exc:
        raise ValueError("parameters must be JSON-serializable without NaN/Inf") from exc
    if len(encoded.encode("utf-8")) > 64 * 1024:
        raise ValueError("parameters payload exceeds size limit")
    return json.loads(encoded)


def _db_path(store: Any) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise ValueError("store.root is required")
    return Path(root) / DB_FILENAME


def _store_lock(store: Any):
    lock = getattr(store, "write_lock", None)
    return lock if lock is not None else nullcontext()


def _connect(db_path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        uri = f"file:{db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    _init_schema(conn)
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS evolution_components (
            component_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('rule', 'factor', 'template_preset', 'risk_guard')),
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            source_draft_id TEXT NOT NULL,
            source_version TEXT NOT NULL DEFAULT '',
            template_id TEXT,
            parameters_json TEXT NOT NULL DEFAULT '{}',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            tags_json TEXT NOT NULL DEFAULT '[]',
            lifecycle TEXT NOT NULL DEFAULT 'candidate'
                CHECK (lifecycle IN ('candidate', 'verified', 'adopted', 'retired')),
            fingerprint TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            adoption_count INTEGER NOT NULL DEFAULT 0,
            lifecycle_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (owner, source_draft_id, fingerprint)
        );

        CREATE INDEX IF NOT EXISTS idx_evolution_components_owner_filter
            ON evolution_components (owner, kind, lifecycle, updated_at DESC);

        CREATE TABLE IF NOT EXISTS evolution_adoptions (
            adoption_id TEXT PRIMARY KEY,
            component_id TEXT NOT NULL
                REFERENCES evolution_components(component_id) ON DELETE CASCADE,
            owner TEXT NOT NULL,
            target_draft_id TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            adopted_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_evolution_adoptions_owner_component
            ON evolution_adoptions (owner, component_id, adopted_at DESC);
        """)


def _row_to_component(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "component_id": row["component_id"],
        "owner": row["owner"],
        "kind": row["kind"],
        "title": row["title"],
        "summary": row["summary"],
        "source_draft_id": row["source_draft_id"],
        "source_version": row["source_version"],
        "template_id": row["template_id"],
        "parameters": json.loads(row["parameters_json"] or "{}"),
        "evidence_refs": json.loads(row["evidence_refs_json"] or "[]"),
        "tags": json.loads(row["tags_json"] or "[]"),
        "lifecycle": row["lifecycle"],
        "fingerprint": row["fingerprint"],
        "version": int(row["version"]),
        "adoption_count": int(row["adoption_count"]),
        "lifecycle_note": row["lifecycle_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _upsert_component(
    conn: sqlite3.Connection,
    *,
    owner: str,
    kind: str,
    title: str,
    summary: str,
    source_draft_id: str,
    source_version: str,
    template_id: str | None,
    parameters: dict[str, Any],
    evidence_refs: list[str],
    tags: list[str],
    lifecycle: str,
    fingerprint: str,
    preserve_higher_lifecycle: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Insert or idempotently update/version-bump a component.

    Returns ``(component_dict, created)``.
    """
    now = _utc_now()
    params_json = _canonical_json(parameters)
    refs_json = _canonical_json(evidence_refs)
    tags_json = _canonical_json(tags)

    existing = conn.execute(
        """
        SELECT * FROM evolution_components
        WHERE owner = ? AND source_draft_id = ? AND fingerprint = ?
        """,
        (owner, source_draft_id, fingerprint),
    ).fetchone()

    if existing is None:
        component_id = f"evc_{uuid4().hex[:16]}"
        conn.execute(
            """
            INSERT INTO evolution_components (
                component_id, owner, kind, title, summary,
                source_draft_id, source_version, template_id,
                parameters_json, evidence_refs_json, tags_json,
                lifecycle, fingerprint, version, adoption_count,
                lifecycle_note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, '', ?, ?)
            """,
            (
                component_id,
                owner,
                kind,
                title,
                summary,
                source_draft_id,
                source_version,
                template_id,
                params_json,
                refs_json,
                tags_json,
                lifecycle,
                fingerprint,
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM evolution_components WHERE component_id = ?",
            (component_id,),
        ).fetchone()
        assert row is not None
        return _row_to_component(row), True

    effective_lifecycle = lifecycle
    if preserve_higher_lifecycle and (
        _LIFECYCLE_RANK.get(existing["lifecycle"], 0) > _LIFECYCLE_RANK.get(lifecycle, 0)
    ):
        effective_lifecycle = existing["lifecycle"]

    merged_refs = list(
        dict.fromkeys([*json.loads(existing["evidence_refs_json"] or "[]"), *evidence_refs])
    )
    merged_tags = list(dict.fromkeys([*json.loads(existing["tags_json"] or "[]"), *tags]))
    merged_refs_json = _canonical_json(merged_refs)
    merged_tags_json = _canonical_json(merged_tags)

    changed = any(
        [
            existing["kind"] != kind,
            existing["title"] != title,
            existing["summary"] != summary,
            existing["source_version"] != source_version,
            existing["template_id"] != template_id,
            existing["parameters_json"] != params_json,
            existing["evidence_refs_json"] != merged_refs_json,
            existing["tags_json"] != merged_tags_json,
            existing["lifecycle"] != effective_lifecycle,
        ]
    )

    if changed:
        next_version = int(existing["version"]) + 1
        conn.execute(
            """
            UPDATE evolution_components
            SET kind = ?,
                title = ?,
                summary = ?,
                source_version = ?,
                template_id = ?,
                parameters_json = ?,
                evidence_refs_json = ?,
                tags_json = ?,
                lifecycle = ?,
                version = ?,
                updated_at = ?
            WHERE component_id = ? AND owner = ?
            """,
            (
                kind,
                title,
                summary,
                source_version,
                template_id,
                params_json,
                merged_refs_json,
                merged_tags_json,
                effective_lifecycle,
                next_version,
                now,
                existing["component_id"],
                owner,
            ),
        )
        row = conn.execute(
            "SELECT * FROM evolution_components WHERE component_id = ?",
            (existing["component_id"],),
        ).fetchone()
        assert row is not None
        return _row_to_component(row), False

    return _row_to_component(existing), False


def register_component(
    store: Any,
    *,
    owner: str,
    kind: str,
    title: str,
    summary: str,
    source_draft_id: str,
    source_version: str = "",
    template_id: str | None = None,
    parameters: dict[str, Any] | None = None,
    evidence_refs: list[str] | None = None,
    tags: list[str] | None = None,
    lifecycle: str = "candidate",
) -> dict[str, Any]:
    """Register or version-bump an L2 reusable research asset for ``owner``."""
    clean_owner = _require_non_empty_str(owner, "owner", max_len=128)
    if not isinstance(kind, str) or kind not in _KIND_SET:
        raise ValueError(f"kind must be one of {VALID_KINDS}")
    clean_title = _require_non_empty_str(title, "title", max_len=_MAX_TITLE_LEN)
    clean_summary = _clean_optional_str(summary, "summary", max_len=_MAX_SUMMARY_LEN)
    clean_draft_id = _require_non_empty_str(source_draft_id, "source_draft_id", max_len=128)
    clean_version = _clean_optional_str(source_version, "source_version", max_len=128)
    clean_template = (
        _clean_optional_str(template_id, "template_id", max_len=128) or None
        if template_id is not None
        else None
    )
    if not isinstance(lifecycle, str) or lifecycle not in _LIFECYCLE_SET:
        raise ValueError(f"lifecycle must be one of {VALID_LIFECYCLES}")
    clean_params = _clean_parameters(parameters)
    clean_refs = _clean_str_list(evidence_refs, "evidence_refs")
    clean_tags = _clean_str_list(tags, "tags")

    fingerprint = (
        "manual:"
        + _sha256_hex(
            _canonical_json(
                {
                    "kind": kind,
                    "title": clean_title.lower(),
                    "template_id": clean_template or "",
                }
            )
        )[:24]
    )

    db_path = _db_path(store)
    with _store_lock(store), _connect(db_path) as conn:
        component, created = _upsert_component(
            conn,
            owner=clean_owner,
            kind=kind,
            title=clean_title,
            summary=clean_summary,
            source_draft_id=clean_draft_id,
            source_version=clean_version,
            template_id=clean_template,
            parameters=clean_params,
            evidence_refs=clean_refs,
            tags=clean_tags,
            lifecycle=lifecycle,
            fingerprint=fingerprint,
            preserve_higher_lifecycle=False,
        )
        conn.commit()

    logger.info(
        "rsi_evolution_component_registered owner=%s component_id=%s kind=%s created=%s version=%s",
        clean_owner,
        component["component_id"],
        kind,
        created,
        component["version"],
    )
    return component


def _usable_records(
    records: list[dict[str, Any]], generation: int | None = None
) -> list[dict[str, Any]]:
    """Filter draft RSI records to current generation and non-superseded entries."""
    if not isinstance(records, list):
        return []
    scoped = [
        r
        for r in records
        if isinstance(r, dict)
        and isinstance(r.get("id"), str)
        and isinstance(r.get("action"), str)
        and isinstance(r.get("result"), dict)
        and (generation is None or r.get("generation", 0) == generation)
    ]
    invalid: set[str] = set()
    latest: dict[tuple[str, str], str] = {}
    for row in scoped:
        action = row["action"]
        inputs = row.get("inputs") if isinstance(row.get("inputs"), list) else []
        if action == "correct":
            affected = row["result"].get("affected")
            invalid.update(i for i in inputs if isinstance(i, str))
            if isinstance(affected, list):
                invalid.update(i for i in affected if isinstance(i, str))
        elif action in ("verify", "review", "decide", "approve") and inputs:
            key = (action, str(inputs[0]))
            if key in latest:
                invalid.add(latest[key])
            latest[key] = row["id"]
    for row in scoped:
        inputs = row.get("inputs") if isinstance(row.get("inputs"), list) else []
        if row["action"] not in ("correct", "verify") and invalid.intersection(inputs):
            invalid.add(row["id"])
    return [row for row in scoped if row["id"] not in invalid]


def _truncate(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _safe_float(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _extract_distill_candidates(
    draft_id: str,
    draft_row: dict[str, Any] | None,
    usable: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Extract deterministic L2 candidate specs from usable RSI draft records."""
    candidates: list[dict[str, Any]] = []
    draft_version = str((draft_row or {}).get("version") or "")

    # 1. Verified evidence rules & factor definitions (verify / extract)
    evidence_recs = [r for r in usable if r["action"] in ("verify", "extract")]
    latest_evidence = evidence_recs[-1] if evidence_recs else None
    seen_factor_sets: set[str] = set()
    if latest_evidence is not None:
        ev_res = latest_evidence["result"]
        ev_version = str(ev_res.get("version") or draft_version or latest_evidence["id"])
        ev_complete = ev_res.get("status") == "complete"
        items = ev_res.get("items") if isinstance(ev_res.get("items"), list) else []
        confirmed_items = [
            item
            for item in items
            if isinstance(item, dict)
            and isinstance(item.get("verification"), dict)
            and item["verification"].get("decision") == "confirmed"
        ]
        for item in confirmed_items:
            item_id = str(item.get("id") or _sha256_hex(_canonical_json(item))[:16])
            raw_kind = str(item.get("kind") or "").strip().lower()
            comp_kind = "factor" if raw_kind in ("factor", "indicator", "因子", "指标") else "rule"
            rule_text = str(item.get("rule") or "").strip()
            quote_text = str(item.get("quote") or "").strip()
            page = item.get("page")
            locator = str(item.get("locator") or "").strip()
            data_rule = item.get("data_rule") if isinstance(item.get("data_rule"), dict) else None

            title = _truncate(rule_text or f"核验规则 ({locator or item_id})", 120)
            summary_parts = [
                p
                for p in [rule_text, f"出处: p.{page} {locator}".strip() if page else locator]
                if p
            ]
            if quote_text:
                summary_parts.append(f"引文: {_truncate(quote_text, 240)}")
            summary = " | ".join(summary_parts) or title

            refs = [latest_evidence["id"], f"item:{item_id}"]
            if isinstance(page, int):
                refs.append(f"page:{page}")
            tags = [
                t
                for t in [
                    str(item.get("kind") or "").strip(),
                    str((data_rule or {}).get("market") or "").strip(),
                ]
                if t
            ]
            if data_rule and isinstance(data_rule.get("strategy"), str):
                tags.append(data_rule["strategy"])

            candidates.append(
                {
                    "kind": comp_kind,
                    "title": title,
                    "summary": summary,
                    "source_version": ev_version,
                    "template_id": data_rule.get("strategy") if data_rule else None,
                    "parameters": deepcopy(data_rule) if data_rule else {},
                    "evidence_refs": refs,
                    "tags": tags,
                    "lifecycle": "verified" if ev_complete else "candidate",
                    "fingerprint": f"distill:{comp_kind}:{item_id}",
                }
            )

            if data_rule and isinstance(data_rule.get("fields"), list):
                fields = [f for f in data_rule["fields"] if isinstance(f, str) and f.strip()]
                factor_key = ",".join(sorted(fields))
                if fields and comp_kind != "factor" and factor_key not in seen_factor_sets:
                    seen_factor_sets.add(factor_key)
                    f_title = (
                        f"核验因子: {fields[0]}"
                        if len(fields) == 1
                        else f"核验因子集 ({len(fields)}): {', '.join(fields[:4])}"
                    )
                    f_summary = (
                        f"来自草稿 {draft_id} 已确认数据规则，覆盖字段 {', '.join(fields)}"
                        + (f"，市场 {data_rule['market']}" if data_rule.get("market") else "")
                        + (f"，窗口 {data_rule['months']} 个月" if data_rule.get("months") else "")
                    )
                    candidates.append(
                        {
                            "kind": "factor",
                            "title": _truncate(f_title, 120),
                            "summary": _truncate(f_summary, 800),
                            "source_version": ev_version,
                            "template_id": data_rule.get("strategy"),
                            "parameters": {
                                "fields": fields,
                                "market": data_rule.get("market"),
                                "months": data_rule.get("months"),
                                "frequency": data_rule.get("frequency"),
                                "end_month": data_rule.get("end_month"),
                            },
                            "evidence_refs": refs,
                            "tags": ["factor", *fields[:6]],
                            "lifecycle": "verified" if ev_complete else "candidate",
                            "fingerprint": f"distill:factor:{_sha256_hex(factor_key)[:16]}",
                        }
                    )

    # 2. Best verified reproduction config -> template_preset
    reproduce_recs = [
        r for r in usable if r["action"] == "reproduce" and r["result"].get("status") == "complete"
    ]
    reviews_by_run: dict[str, list[dict[str, Any]]] = {}
    for rec in usable:
        if rec["action"] == "review":
            run_id = rec["result"].get("run_id")
            if isinstance(run_id, str):
                reviews_by_run.setdefault(run_id, []).append(rec)

    approved_by_run: dict[str, dict[str, Any]] = {}
    for rec in usable:
        if rec["action"] == "decide" and rec["result"].get("decision") == "approve":
            run_id = rec["result"].get("run_id")
            if isinstance(run_id, str):
                approved_by_run[run_id] = rec

    if reproduce_recs:

        def _run_rank(rec: dict[str, Any]) -> tuple[int, int, float, float, str]:
            rid = rec["id"]
            res = rec["result"]
            is_approved = 1 if rid in approved_by_run else 0
            run_reviews = reviews_by_run.get(rid, [])
            is_passed = (
                1
                if any(
                    rv["result"].get("status") == "complete"
                    and rv["result"].get("conclusion") == "pass"
                    for rv in run_reviews
                )
                else 0
            )
            perf = res.get("performance") if isinstance(res.get("performance"), dict) else {}
            sharpe = _safe_float(perf.get("sharpe_zero_rf"))
            cagr = _safe_float(perf.get("cagr"))
            return (
                is_approved,
                is_passed,
                sharpe if sharpe is not None else -1e9,
                cagr if cagr is not None else -1e9,
                str(rec.get("created_at") or ""),
            )

        best_run = max(reproduce_recs, key=_run_rank)
        res = best_run["result"]
        template_id = str(res.get("strategy_template") or res.get("rule") or "").strip() or None
        variant = str(res.get("variant") or "original").strip()
        market = str(
            res.get("target_market") or res.get("input_market") or res.get("source_market") or ""
        ).strip()
        label = strategy_label(template_id) if template_id else "复现策略预设"
        title = f"{label} · {market} ({variant})" if market else f"{label} ({variant})"

        sample_range = ""
        if res.get("sample_start") and res.get("sample_end"):
            sample_range = f"样本期 {res['sample_start']}–{res['sample_end']}"
        perf = res.get("performance") if isinstance(res.get("performance"), dict) else None
        perf_parts: list[str] = []
        if perf is not None:
            cagr = _safe_float(perf.get("cagr"))
            mdd = _safe_float(perf.get("max_drawdown"))
            sharpe = _safe_float(perf.get("sharpe_zero_rf"))
            if cagr is not None:
                perf_parts.append(f"CAGR {cagr * 100:.2f}%")
            if mdd is not None:
                perf_parts.append(f"MaxDD {mdd * 100:.2f}%")
            if sharpe is not None:
                perf_parts.append(f"Sharpe {sharpe:.2f}")

        summary_bits = [
            f"策略模板 {template_id or 'custom'}",
            f"版本 {variant}",
            sample_range,
            " / ".join(perf_parts),
        ]
        summary = "；".join(b for b in summary_bits if b)

        refs = [best_run["id"]]
        if isinstance(res.get("coverage_id"), str) and res["coverage_id"]:
            refs.append(res["coverage_id"])
        passed_reviews = [
            rv
            for rv in reviews_by_run.get(best_run["id"], [])
            if rv["result"].get("status") == "complete" and rv["result"].get("conclusion") == "pass"
        ]
        if passed_reviews:
            refs.append(passed_reviews[-1]["id"])
        decide_rec = approved_by_run.get(best_run["id"])
        if decide_rec is not None:
            refs.append(decide_rec["id"])

        raw_params = res.get("template_params") or res.get("parameters") or {}
        params = deepcopy(raw_params) if isinstance(raw_params, dict) else {}
        tags = [
            t for t in [template_id or "", variant, str(res.get("sample_use") or ""), market] if t
        ]
        is_verified = bool(passed_reviews or decide_rec)
        fp_key = f"{template_id or 'custom'}:{market or 'default'}:{variant}"

        candidates.append(
            {
                "kind": "template_preset",
                "title": _truncate(title, 120),
                "summary": _truncate(summary, 800),
                "source_version": best_run["id"],
                "template_id": template_id,
                "parameters": params,
                "evidence_refs": refs,
                "tags": tags,
                "lifecycle": "verified" if is_verified else "candidate",
                "fingerprint": f"distill:template_preset:{_sha256_hex(fp_key)[:16]}",
            }
        )

    # 3. Approved improvements & simulation risk limits / review counterexamples -> risk_guard
    has_risk_guard = False
    for rec in usable:
        if rec["action"] == "improve" and rec["result"].get("status") == "complete":
            res = rec["result"]
            decision = res.get("decision")
            control = res.get("control") if isinstance(res.get("control"), dict) else {}
            factor = str(control.get("factor") or "threshold")
            before_v = control.get("before")
            after_v = control.get("after")
            causes = res.get("cause") if isinstance(res.get("cause"), list) else []
            reason = str(res.get("reason") or "").strip()
            title = (
                f"单因子改进护栏: {factor} ({before_v} -> {after_v})"
                if before_v is not None and after_v is not None
                else f"复盘改进护栏: {factor}"
            )
            summary_bits = [
                f"审议结论: {decision or 'pending'}",
                f"偏差归因: {'、'.join(str(c) for c in causes if c)}" if causes else "",
                reason,
                "须重验后再启用 (activated=false)",
            ]
            refs = [rec["id"]]
            for ref_key in ("review_id", "start_id"):
                val = res.get(ref_key)
                if isinstance(val, str) and val:
                    refs.append(val)
            for ref_key in ("baseline_id", "candidate_id"):
                val = control.get(ref_key)
                if isinstance(val, str) and val:
                    refs.append(val)
            candidates.append(
                {
                    "kind": "risk_guard",
                    "title": _truncate(title, 120),
                    "summary": _truncate("；".join(b for b in summary_bits if b), 800),
                    "source_version": str(control.get("candidate_id") or rec["id"]),
                    "template_id": None,
                    "parameters": {
                        "factor": factor,
                        "before": before_v,
                        "after": after_v,
                        "decision": decision,
                        "requires_revalidation": bool(res.get("requires_revalidation", True)),
                        "activated": bool(res.get("activated", False)),
                    },
                    "evidence_refs": refs,
                    "tags": [t for t in ["improvement", factor, str(decision or "")] if t],
                    "lifecycle": "verified" if decision == "adopt" else "candidate",
                    "fingerprint": f"distill:improve:{rec['id']}",
                }
            )
            has_risk_guard = True

    for rec in usable:
        if rec["action"] == "freeze" and rec["result"].get("status") == "complete":
            res = rec["result"]
            limits = res.get("limits") if isinstance(res.get("limits"), dict) else {}
            if not limits:
                continue
            approved_match = next(
                (
                    a
                    for a in usable
                    if a["action"] == "approve"
                    and a["result"].get("freeze_id") == rec["id"]
                    and a["result"].get("decision") == "approve"
                ),
                None,
            )
            refs = [rec["id"]]
            if approved_match is not None:
                refs.append(approved_match["id"])
            title = f"模拟风控限额 · {res.get('account') or draft_id}"
            summary = (
                f"单笔上限 {limits.get('max_order_value')}，"
                f"观察期 {res.get('duration')} 天，"
                f"必经事件 {', '.join(res.get('required_events') or [])}"
            )
            candidates.append(
                {
                    "kind": "risk_guard",
                    "title": _truncate(title, 120),
                    "summary": _truncate(summary, 800),
                    "source_version": str(res.get("version") or rec["id"]),
                    "template_id": None,
                    "parameters": {
                        "limits": deepcopy(limits),
                        "duration": res.get("duration"),
                        "required_events": list(res.get("required_events") or []),
                    },
                    "evidence_refs": refs,
                    "tags": ["risk_guard", "simulation_limits"],
                    "lifecycle": "verified" if approved_match is not None else "candidate",
                    "fingerprint": f"distill:freeze:{rec['id']}",
                }
            )
            has_risk_guard = True

    if not has_risk_guard:
        for rec in usable:
            if (
                rec["action"] == "review"
                and rec["result"].get("status") == "complete"
                and rec["result"].get("conclusion") == "pass"
            ):
                res = rec["result"]
                counterexamples = [
                    str(c).strip()
                    for c in (res.get("counterexamples") or [])
                    if isinstance(c, str) and c.strip()
                ]
                if not counterexamples:
                    continue
                refs = [rec["id"]]
                if isinstance(res.get("run_id"), str) and res["run_id"]:
                    refs.append(res["run_id"])
                candidates.append(
                    {
                        "kind": "risk_guard",
                        "title": _truncate(f"独立复核反例护栏 ({len(counterexamples)} 条)", 120),
                        "summary": _truncate("；".join(counterexamples), 800),
                        "source_version": str(res.get("run_id") or rec["id"]),
                        "template_id": None,
                        "parameters": {"counterexamples": counterexamples},
                        "evidence_refs": refs,
                        "tags": ["review_counterexamples", "risk_guard"],
                        "lifecycle": "verified",
                        "fingerprint": f"distill:review_guard:{rec['id']}",
                    }
                )
                break

    return candidates


def distill_from_draft(store: Any, *, owner: str, draft_id: str) -> dict[str, Any]:
    """Distill L2 reusable research components from an owner's RSI draft ledger.

    Fail-closed if the draft does not belong to ``owner`` or has no usable RSI entries.
    Idempotent by ``(owner, source_draft_id, fingerprint)``.
    """
    clean_owner = _require_non_empty_str(owner, "owner", max_len=128)
    clean_draft_id = _require_non_empty_str(draft_id, "draft_id", max_len=128)

    with _store_lock(store):
        data = getattr(store, "data", None)
        if not isinstance(data, dict):
            raise KeyError("draft_not_found")

        owner_drafts = data.get("research_drafts", {}).get(clean_owner, {}).get("items", {})
        owner_projects = data.get("research_rsi", {}).get(clean_owner, {})

        draft_row = owner_drafts.get(clean_draft_id) if isinstance(owner_drafts, dict) else None
        project = owner_projects.get(clean_draft_id) if isinstance(owner_projects, dict) else None

        if draft_row is None and project is None:
            raise KeyError("draft_not_found")

        records = project.get("records", []) if isinstance(project, dict) else []
        generation = (
            int(draft_row["generation"])
            if isinstance(draft_row, dict) and isinstance(draft_row.get("generation"), int)
            else None
        )
        usable = _usable_records(records, generation=generation)
        if not usable:
            raise ValueError("draft_has_no_usable_rsi_entries")

        specs = _extract_distill_candidates(clean_draft_id, draft_row, usable)
        if not specs:
            raise ValueError("draft_has_no_usable_rsi_entries")

        db_path = _db_path(store)
        distilled: list[dict[str, Any]] = []
        created_count = 0
        updated_count = 0
        with _connect(db_path) as conn:
            for spec in specs:
                comp, created = _upsert_component(
                    conn,
                    owner=clean_owner,
                    kind=spec["kind"],
                    title=spec["title"],
                    summary=spec["summary"],
                    source_draft_id=clean_draft_id,
                    source_version=spec["source_version"],
                    template_id=spec["template_id"],
                    parameters=_clean_parameters(spec["parameters"]),
                    evidence_refs=_clean_str_list(spec["evidence_refs"], "evidence_refs"),
                    tags=_clean_str_list(spec["tags"], "tags"),
                    lifecycle=spec["lifecycle"],
                    fingerprint=spec["fingerprint"],
                    preserve_higher_lifecycle=True,
                )
                distilled.append(comp)
                if created:
                    created_count += 1
                else:
                    updated_count += 1
            conn.commit()

    logger.info(
        "rsi_evolution_distilled owner=%s draft_id=%s total=%s created=%s updated=%s",
        clean_owner,
        clean_draft_id,
        len(distilled),
        created_count,
        updated_count,
    )
    return {
        "owner": clean_owner,
        "draft_id": clean_draft_id,
        "distilled_count": len(distilled),
        "created_count": created_count,
        "updated_count": updated_count,
        "components": distilled,
    }


def update_component_lifecycle(
    store: Any,
    *,
    owner: str,
    component_id: str,
    lifecycle: str,
    note: str = "",
    target_draft_id: str | None = None,
) -> dict[str, Any]:
    """Update lifecycle of an owner's L2 component and optionally record an adoption link."""
    clean_owner = _require_non_empty_str(owner, "owner", max_len=128)
    clean_comp_id = _require_non_empty_str(component_id, "component_id", max_len=128)
    if not isinstance(lifecycle, str) or lifecycle not in _LIFECYCLE_SET:
        raise ValueError(f"lifecycle must be one of {VALID_LIFECYCLES}")
    clean_note = _clean_optional_str(note, "note", max_len=_MAX_NOTE_LEN)
    clean_target_draft = (
        _clean_optional_str(target_draft_id, "target_draft_id", max_len=128) or None
        if target_draft_id is not None
        else None
    )

    db_path = _db_path(store)
    now = _utc_now()
    adoption_record: dict[str, Any] | None = None

    with _store_lock(store), _connect(db_path) as conn:
        existing = conn.execute(
            """
            SELECT * FROM evolution_components
            WHERE component_id = ? AND owner = ?
            """,
            (clean_comp_id, clean_owner),
        ).fetchone()
        if existing is None:
            raise KeyError("component_not_found")

        new_adoption_count = int(existing["adoption_count"])
        if clean_target_draft is not None:
            adoption_id = f"eva_{uuid4().hex[:16]}"
            conn.execute(
                """
                INSERT INTO evolution_adoptions (
                    adoption_id, component_id, owner, target_draft_id, note, adopted_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    adoption_id,
                    clean_comp_id,
                    clean_owner,
                    clean_target_draft,
                    clean_note,
                    now,
                ),
            )
            new_adoption_count += 1
            adoption_record = {
                "adoption_id": adoption_id,
                "component_id": clean_comp_id,
                "owner": clean_owner,
                "target_draft_id": clean_target_draft,
                "note": clean_note,
                "adopted_at": now,
            }

        conn.execute(
            """
            UPDATE evolution_components
            SET lifecycle = ?,
                lifecycle_note = ?,
                adoption_count = ?,
                updated_at = ?
            WHERE component_id = ? AND owner = ?
            """,
            (
                lifecycle,
                clean_note,
                new_adoption_count,
                now,
                clean_comp_id,
                clean_owner,
            ),
        )
        row = conn.execute(
            "SELECT * FROM evolution_components WHERE component_id = ? AND owner = ?",
            (clean_comp_id, clean_owner),
        ).fetchone()
        conn.commit()

    assert row is not None
    result = _row_to_component(row)
    if adoption_record is not None:
        result["last_adoption"] = adoption_record
    logger.info(
        "rsi_evolution_lifecycle_updated owner=%s component_id=%s lifecycle=%s adopted_target=%s",
        clean_owner,
        clean_comp_id,
        lifecycle,
        clean_target_draft or "",
    )
    return result


def list_components(
    store: Any,
    *,
    owner: str,
    kind: str | None = None,
    lifecycle: str | None = None,
    q: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """List an owner's L2 reusable components with optional kind, lifecycle, and query filters."""
    clean_owner = _require_non_empty_str(owner, "owner", max_len=128)
    if kind is not None and (not isinstance(kind, str) or kind not in _KIND_SET):
        raise ValueError(f"kind must be one of {VALID_KINDS}")
    if lifecycle is not None and (
        not isinstance(lifecycle, str) or lifecycle not in _LIFECYCLE_SET
    ):
        raise ValueError(f"lifecycle must be one of {VALID_LIFECYCLES}")
    if type(limit) is not int or not (1 <= limit <= _MAX_LIMIT):
        raise ValueError(f"limit must be an integer between 1 and {_MAX_LIMIT}")
    clean_q = _clean_optional_str(q, "q", max_len=200).lower() if q is not None else ""

    counts_by_kind = {k: 0 for k in VALID_KINDS}
    counts_by_lifecycle = {lc: 0 for lc in VALID_LIFECYCLES}
    db_path = _db_path(store)
    if not db_path.exists():
        return {
            "owner": clean_owner,
            "items": [],
            "total": 0,
            "counts_by_kind": counts_by_kind,
            "counts_by_lifecycle": counts_by_lifecycle,
        }

    with _store_lock(store), _connect(db_path, readonly=True) as conn:
        for k_row in conn.execute(
            "SELECT kind, COUNT(*) AS cnt FROM evolution_components WHERE owner = ? GROUP BY kind",
            (clean_owner,),
        ):
            if k_row["kind"] in counts_by_kind:
                counts_by_kind[k_row["kind"]] = int(k_row["cnt"])
        for lc_row in conn.execute(
            "SELECT lifecycle, COUNT(*) AS cnt FROM evolution_components WHERE owner = ? GROUP BY lifecycle",
            (clean_owner,),
        ):
            if lc_row["lifecycle"] in counts_by_lifecycle:
                counts_by_lifecycle[lc_row["lifecycle"]] = int(lc_row["cnt"])

        clauses = ["owner = ?"]
        params: list[Any] = [clean_owner]
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        if lifecycle is not None:
            clauses.append("lifecycle = ?")
            params.append(lifecycle)
        if clean_q:
            like = f"%{clean_q}%"
            clauses.append(
                "(LOWER(title) LIKE ? OR LOWER(summary) LIKE ? OR LOWER(source_draft_id) LIKE ? "
                "OR LOWER(COALESCE(template_id, '')) LIKE ? OR LOWER(tags_json) LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        where_sql = " AND ".join(clauses)
        total_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM evolution_components WHERE {where_sql}",
            params,
        ).fetchone()
        total = int(total_row["cnt"]) if total_row is not None else 0

        rows = conn.execute(
            f"""
            SELECT * FROM evolution_components
            WHERE {where_sql}
            ORDER BY updated_at DESC, created_at DESC, component_id ASC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

    return {
        "owner": clean_owner,
        "items": [_row_to_component(r) for r in rows],
        "total": total,
        "counts_by_kind": counts_by_kind,
        "counts_by_lifecycle": counts_by_lifecycle,
    }


def _extract_month(stamp: Any) -> str | None:
    if not isinstance(stamp, str):
        return None
    match = _MONTH_RE.match(stamp.strip())
    return match.group(1) if match else None


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def compute_research_progress(store: Any, *, owner: str, months: int = 6) -> dict[str, Any]:
    """Read-only L3 longitudinal progress evaluation across owner's drafts and L2 registry.

    Never mutates store or database state, and never fabricates rates when a
    denominator is zero (returns ``None``).
    """
    clean_owner = _require_non_empty_str(owner, "owner", max_len=128)
    if type(months) is not int or not (1 <= months <= 24):
        raise ValueError("months must be an integer between 1 and 24")

    with _store_lock(store):
        data = getattr(store, "data", None)
        owner_drafts = (
            data.get("research_drafts", {}).get(clean_owner, {}).get("items", {})
            if isinstance(data, dict)
            else {}
        )
        owner_projects = (
            data.get("research_rsi", {}).get(clean_owner, {}) if isinstance(data, dict) else {}
        )
        if not isinstance(owner_drafts, dict):
            owner_drafts = {}
        if not isinstance(owner_projects, dict):
            owner_projects = {}

        draft_ids = sorted(set(owner_drafts.keys()) | set(owner_projects.keys()))
        total_drafts = len(draft_ids)
        verified_drafts = 0
        reproduced_drafts = 0
        approved_drafts = 0
        improved_drafts = 0

        reproduction_runs_total = 0
        reproduction_runs_passed = 0
        approval_eligible_drafts = 0
        improvement_decided_drafts = 0

        month_drafts: dict[str, set[str]] = {}
        month_repro: dict[str, int] = {}
        month_approvals: dict[str, int] = {}
        month_components: dict[str, int] = {}

        for did in draft_ids:
            drow = owner_drafts.get(did)
            proj = owner_projects.get(did)
            raw_records = proj.get("records", []) if isinstance(proj, dict) else []
            generation = (
                int(drow["generation"])
                if isinstance(drow, dict) and isinstance(drow.get("generation"), int)
                else None
            )
            usable = _usable_records(raw_records, generation=generation)

            has_verified = False
            has_reproduced = False
            has_reviewed_or_decided = False
            has_approved = False
            has_improve_decision = False
            has_improve_adopted = False
            touched_months: set[str] = set()

            for rec in usable:
                action = rec["action"]
                res = rec["result"]
                status = res.get("status")
                month = _extract_month(rec.get("created_at"))
                if month:
                    touched_months.add(month)

                if action == "verify" and status == "complete":
                    has_verified = True
                elif action == "extract" and status == "complete":
                    items = res.get("items") if isinstance(res.get("items"), list) else []
                    if items and all(
                        isinstance(i, dict)
                        and isinstance(i.get("verification"), dict)
                        and i["verification"].get("decision") == "confirmed"
                        for i in items
                    ):
                        has_verified = True

                if action == "reproduce":
                    reproduction_runs_total += 1
                    if month:
                        month_repro[month] = month_repro.get(month, 0) + 1
                    if status == "complete":
                        reproduction_runs_passed += 1
                        has_reproduced = True

                if action in ("review", "decide"):
                    has_reviewed_or_decided = True

                if (
                    action in ("decide", "approve")
                    and status == "complete"
                    and res.get("decision") == "approve"
                ):
                    has_approved = True
                    if month:
                        month_approvals[month] = month_approvals.get(month, 0) + 1

                if action == "improve" and status == "complete":
                    decision = res.get("decision")
                    if decision in ("adopt", "reject"):
                        has_improve_decision = True
                    if decision == "adopt":
                        has_improve_adopted = True

            if not touched_months and isinstance(drow, dict):
                as_of_month = _extract_month(drow.get("as_of"))
                if as_of_month:
                    touched_months.add(as_of_month)

            for m in touched_months:
                month_drafts.setdefault(m, set()).add(did)

            if has_verified:
                verified_drafts += 1
            if has_reproduced:
                reproduced_drafts += 1
            if has_reproduced or has_reviewed_or_decided or has_approved:
                approval_eligible_drafts += 1
            if has_approved:
                approved_drafts += 1
            if has_improve_decision:
                improvement_decided_drafts += 1
            if has_improve_adopted:
                improved_drafts += 1

        reusable_components_total = 0
        verified_components_count = 0
        total_adoptions = 0
        db_path = _db_path(store)
        if db_path.exists():
            with _connect(db_path, readonly=True) as conn:
                agg = conn.execute(
                    """
                    SELECT
                        COUNT(*) AS total_cnt,
                        COALESCE(SUM(CASE WHEN lifecycle IN ('verified', 'adopted') THEN 1 ELSE 0 END), 0) AS verified_cnt,
                        COALESCE(SUM(adoption_count), 0) AS adoptions_sum
                    FROM evolution_components
                    WHERE owner = ?
                    """,
                    (clean_owner,),
                ).fetchone()
                if agg is not None:
                    reusable_components_total = int(agg["total_cnt"] or 0)
                    verified_components_count = int(agg["verified_cnt"] or 0)
                    total_adoptions = int(agg["adoptions_sum"] or 0)

                for c_row in conn.execute(
                    "SELECT created_at FROM evolution_components WHERE owner = ?",
                    (clean_owner,),
                ):
                    cm = _extract_month(c_row["created_at"])
                    if cm:
                        month_components[cm] = month_components.get(cm, 0) + 1

    all_months = sorted(
        set(month_drafts.keys())
        | set(month_repro.keys())
        | set(month_approvals.keys())
        | set(month_components.keys())
    )
    selected_months = all_months[-months:]
    monthly_trend = [
        {
            "month": m,
            "drafts_touched": len(month_drafts.get(m, set())),
            "reproductions_run": month_repro.get(m, 0),
            "approvals": month_approvals.get(m, 0),
            "components_distilled": month_components.get(m, 0),
        }
        for m in selected_months
    ]

    if total_drafts < 2 and reusable_components_total == 0:
        maturity_status = "insufficient_history"
    elif approved_drafts >= 1 and reusable_components_total >= 1:
        maturity_status = "compounding"
    else:
        maturity_status = "building"

    return {
        "owner": clean_owner,
        "total_drafts": total_drafts,
        "verified_drafts": verified_drafts,
        "reproduced_drafts": reproduced_drafts,
        "approved_drafts": approved_drafts,
        "improved_drafts": improved_drafts,
        "verification_rate": _rate(verified_drafts, total_drafts),
        "reproduction_pass_rate": _rate(reproduction_runs_passed, reproduction_runs_total),
        "approval_rate": _rate(approved_drafts, approval_eligible_drafts),
        "improvement_adoption_rate": _rate(improved_drafts, improvement_decided_drafts),
        "reusable_components_total": reusable_components_total,
        "verified_components_count": verified_components_count,
        "total_adoptions": total_adoptions,
        "monthly_trend": monthly_trend,
        "maturity_status": maturity_status,
    }
