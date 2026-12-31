"""Word-level inline diff segments and deterministic numeric consistency checker."""

from __future__ import annotations

import difflib
import re
import time
from typing import Any

from .models import (
    _CITATION_MARKER_PATTERN,
    _KNOWN_UNITS,
    _NUMBER_PATTERN,
    _PERIOD_PATTERNS,
    _TOKEN_RE,
    _UNIT_SYNONYM_GROUPS,
    _VALUE_TOLERANCE,
)


def build_diff_segments(original_text: str, new_text: str) -> list[dict[str, str]]:
    """Produce fine-grained inline Track Changes segments (`eq` / `del` / `ins`)."""
    orig_tokens = _TOKEN_RE.findall(original_text or "")
    new_tokens = _TOKEN_RE.findall(new_text or "")
    matcher = difflib.SequenceMatcher(a=orig_tokens, b=new_tokens, autojunk=False)
    segments: list[dict[str, str]] = []

    def _push(op: str, text: str) -> None:
        if not text:
            return
        if segments and segments[-1]["op"] == op:
            segments[-1]["text"] += text
        else:
            segments.append({"op": op, "text": text})

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            _push("eq", "".join(orig_tokens[i1:i2]))
        elif tag == "delete":
            _push("del", "".join(orig_tokens[i1:i2]))
        elif tag == "insert":
            _push("ins", "".join(new_tokens[j1:j2]))
        elif tag == "replace":
            _push("del", "".join(orig_tokens[i1:i2]))
            _push("ins", "".join(new_tokens[j1:j2]))
    return segments


def _extract_unit_near(text: str, pos: int, num_str: str) -> str:
    after = text[pos + len(num_str) : min(len(text), pos + len(num_str) + 10)]
    for unit in _KNOWN_UNITS:
        if unit in after[: len(unit) + 2]:
            return unit
    before = text[max(0, pos - 5) : pos]
    for unit in _KNOWN_UNITS:
        if unit in before:
            return unit
    return ""


def _extract_period_near(text: str, pos: int) -> str:
    w_start = max(0, pos - 30)
    w_end = min(len(text), pos + 30)
    window = text[w_start:w_end]
    best = ""
    best_dist = float("inf")
    for pat in _PERIOD_PATTERNS:
        for match in pat.finditer(window):
            mid = (match.start() + match.end()) // 2
            dist = abs(mid - (pos - w_start))
            if dist < best_dist:
                best_dist = dist
                best = match.group(0)
    return best


def _extract_numeric_tokens(text: str) -> list[dict[str, Any]]:
    if not text:
        return []
    clean = _CITATION_MARKER_PATTERN.sub("", text)
    tokens: list[dict[str, Any]] = []
    for match in _NUMBER_PATTERN.finditer(clean):
        n_str = match.group()
        val = float(n_str)
        if len(n_str) == 4 and 1990 <= int(val) <= 2099:
            continue
        start = match.start()
        if start >= 1 and clean[start - 1] == "第":
            continue
        tokens.append(
            {
                "value": val,
                "raw": n_str,
                "unit": _extract_unit_near(clean, start, n_str),
                "period": _extract_period_near(clean, start),
            }
        )
    return tokens


def _units_match(a: str, b: str) -> bool:
    la, lb = a.strip().lower(), b.strip().lower()
    if la == lb:
        return True
    return any(la in grp and lb in grp for grp in _UNIT_SYNONYM_GROUPS)


def _periods_match(a: str, b: str) -> bool:
    pa, pb = a.strip(), b.strip()
    if not pa or not pb or pa == pb:
        return True
    rel = {"同比", "环比", "去年同期", "上季度", "年初至今", "本季"}
    if any(r in pa for r in rel) or any(r in pb for r in rel):
        return True

    def _yr(s: str) -> int | None:
        m = re.search(r"(\d{4})", s)
        return int(m.group(1)) if m else None

    def _qtr(s: str) -> int | None:
        m = re.search(r"[Qq]([1-4])", s)
        if m:
            return int(m.group(1))
        m2 = re.search(r"第?\s*([一二三四1-4])\s*季度", s)
        if m2:
            return {"一": 1, "二": 2, "三": 3, "四": 4, "1": 1, "2": 2, "3": 3, "4": 4}.get(
                m2.group(1)
            )
        return None

    ya, yb = _yr(pa), _yr(pb)
    if ya is not None and yb is not None and ya != yb:
        return False
    qa, qb = _qtr(pa), _qtr(pb)
    return not (qa is not None and qb is not None and qa != qb)


def check_proposal_numbers(
    original_text: str,
    proposed_text: str,
    *,
    evidence_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministically verify numbers in proposed text against original & workbook evidence."""
    orig_tokens = _extract_numeric_tokens(original_text)
    ev_tokens: list[dict[str, Any]] = []
    for ev in evidence_texts or []:
        ev_tokens.extend(_extract_numeric_tokens(ev))
    ref_tokens = orig_tokens + ev_tokens
    prop_tokens = _extract_numeric_tokens(proposed_text)

    issues: list[dict[str, Any]] = []
    matched_orig_indices: set[int] = set()

    for pt in prop_tokens:
        pval = pt["value"]
        if pval == 0 and any(rt["value"] == 0 for rt in ref_tokens):
            continue
        best_idx = -1
        best_err = float("inf")
        best_ref: dict[str, Any] | None = None
        for idx, rt in enumerate(ref_tokens):
            rval = rt["value"]
            err = (
                (0.0 if pval == 0 else float("inf")) if rval == 0 else abs(pval - rval) / abs(rval)
            )
            if err < _VALUE_TOLERANCE and err < best_err:
                best_err = err
                best_ref = rt
                best_idx = idx
        if best_ref is None:
            if ref_tokens:
                issues.append(
                    {
                        "category": "fabricated_number",
                        "severity": "error",
                        "description": f"修订中的数字「{pt['raw']}{pt['unit']}」在原文或配套底稿中未找到依据",
                        "original_value": None,
                        "proposed_value": f"{pt['raw']}{pt['unit']}",
                        "suggested_fix": "请核对数值来源，或恢复原文数据",
                    }
                )
            continue

        if best_idx < len(orig_tokens):
            matched_orig_indices.add(best_idx)
        if best_err > 1e-9:
            issues.append(
                {
                    "category": "number_changed",
                    "severity": "warning",
                    "description": (
                        f"数值发生变动：原文「{best_ref['raw']}{best_ref['unit']}」→"
                        f" 修订「{pt['raw']}{pt['unit']}」"
                    ),
                    "original_value": f"{best_ref['raw']}{best_ref['unit']}",
                    "proposed_value": f"{pt['raw']}{pt['unit']}",
                    "suggested_fix": "确认是否为预期数据更新",
                }
            )
        if pt["unit"] and best_ref["unit"] and not _units_match(pt["unit"], best_ref["unit"]):
            issues.append(
                {
                    "category": "unit_mismatch",
                    "severity": "warning",
                    "description": (
                        f"单位不一致：原文使用「{best_ref['unit']}」，修订改为「{pt['unit']}」"
                    ),
                    "original_value": f"{best_ref['raw']}{best_ref['unit']}",
                    "proposed_value": f"{pt['raw']}{pt['unit']}",
                    "suggested_fix": f"将单位统一为「{best_ref['unit']}」",
                }
            )
        if (
            pt["period"]
            and best_ref["period"]
            and not _periods_match(pt["period"], best_ref["period"])
        ):
            issues.append(
                {
                    "category": "period_mismatch",
                    "severity": "info",
                    "description": (
                        f"期间表述变化：原文「{best_ref['period']}」→ 修订「{pt['period']}」"
                    ),
                    "original_value": best_ref["period"],
                    "proposed_value": pt["period"],
                    "suggested_fix": f"核对期间是否应保持为「{best_ref['period']}」",
                }
            )

    for idx, ot in enumerate(orig_tokens):
        if idx not in matched_orig_indices and ot["value"] != 0:
            issues.append(
                {
                    "category": "number_changed",
                    "severity": "warning",
                    "description": f"原文数字「{ot['raw']}{ot['unit']}」在修订稿中缺失",
                    "original_value": f"{ot['raw']}{ot['unit']}",
                    "proposed_value": None,
                    "suggested_fix": "如非刻意精简，建议保留关键数值",
                }
            )

    if any(i["severity"] == "error" or i["category"] == "unit_mismatch" for i in issues):
        status = "warning"
    elif issues:
        status = "changed"
    else:
        status = "consistent"

    return {
        "status": status,
        "original_numbers": [f"{t['raw']}{t['unit']}" for t in orig_tokens],
        "proposed_numbers": [f"{t['raw']}{t['unit']}" for t in prop_tokens],
        "issues": issues,
        "checked_at": time.time(),
    }


def _aggregate_numeric_checks(checks: list[dict[str, Any]]) -> dict[str, Any]:
    if not checks:
        return {
            "status": "consistent",
            "original_numbers": [],
            "proposed_numbers": [],
            "issues": [],
            "checked_at": time.time(),
        }
    all_issues: list[dict[str, Any]] = []
    orig_nums: list[str] = []
    prop_nums: list[str] = []
    status = "consistent"
    for chk in checks:
        all_issues.extend(chk.get("issues") or [])
        orig_nums.extend(chk.get("original_numbers") or [])
        prop_nums.extend(chk.get("proposed_numbers") or [])
        if chk.get("status") == "warning":
            status = "warning"
        elif chk.get("status") == "changed" and status != "warning":
            status = "changed"
    return {
        "status": status,
        "original_numbers": orig_nums,
        "proposed_numbers": prop_nums,
        "issues": all_issues,
        "checked_at": time.time(),
    }
