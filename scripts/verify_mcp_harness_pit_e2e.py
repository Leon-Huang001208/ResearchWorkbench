#!/usr/bin/env python3
"""Read-only E2E verification script for /mcp/harness 6 rwb_pit_* tools.

Security invariants:
- NEVER reads OS Keychain or fabricates a Personal Access Token (PAT).
- Reads `RWB_HARNESS_PAT` strictly from the caller's environment; fails closed with
  `MANUAL_REQUIRED` when unset.
- Strictly sanitizes all output so raw PAT strings can never appear in stdout,
  JSON receipts, or Markdown reports.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from core.observability import get_logger

    log = get_logger(__name__)
except (ImportError, ModuleNotFoundError):  # pragma: no cover - standalone fallback
    import logging

    log = logging.getLogger(__name__)

DEFAULT_HARNESS_URL = "https://mac-mini.tail947973.ts.net/mcp/harness"
EXPECTED_PIT_TOOLS: tuple[str, ...] = (
    "rwb_pit_allocate",
    "rwb_pit_diagnose_stock",
    "rwb_pit_query_stock_waves",
    "rwb_pit_pattern_probabilities",
    "rwb_pit_industry_cycles",
    "rwb_pit_wisdom_audit",
)


def mask_pat(raw_pat: str) -> str:
    s = str(raw_pat or "").strip()
    if s.startswith("rwb_pat_"):
        return f"rwb_pat_*** (len={len(s)})"
    return f"*** (len={len(s)})"


def _sanitize_text(text: str, raw_pat: str) -> str:
    if raw_pat and raw_pat in text:
        return text.replace(raw_pat, "[REDACTED_PAT]")
    return text


def _post_jsonrpc(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: float = 20.0,
) -> tuple[int, dict[str, str], Any]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "rwb-pit-e2e-verifier/1.0",
        **headers,
    }
    req = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(resp.status)
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {"raw_text": raw[:400]}
            return status, resp_headers, parsed
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"raw_text": raw[:400]}
        resp_headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), resp_headers, parsed
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {}, {"network_error": str(exc)}


def run_verification(
    *,
    url: str = DEFAULT_HARNESS_URL,
    pat: str = "",
    symbol: str = "300308.SZ",
    timeout: float = 20.0,
    poster=_post_jsonrpc,
) -> dict[str, Any]:
    """Execute sanitized read-only verification against /mcp/harness."""
    now_iso = datetime.now(UTC).isoformat()
    clean_pat = str(pat or "").strip()
    if not clean_pat:
        return {
            "status": "MANUAL_REQUIRED",
            "reason": "RWB_HARNESS_PAT_NOT_SET",
            "timestamp": now_iso,
            "target_url": url,
            "expected_tools": list(EXPECTED_PIT_TOOLS),
            "instructions": (
                "请由用户提供测试用可吊销只读 PAT，通过环境变量 "
                "`RWB_HARNESS_PAT=rwb_pat_... python3 scripts/verify_mcp_harness_pit_e2e.py` "
                "执行外部宿主实测（严禁绕过 OS Keychain 或写入仓库文件）。"
            ),
        }

    checks: list[dict[str, Any]] = []
    auth_headers = {
        "Authorization": f"Bearer {clean_pat}",
        "X-RWB-Client": "Codex",
    }

    # 1. Negative auth check (unauthenticated must be rejected with 401)
    unauth_status, _, _ = poster(
        url,
        {"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}},
        headers={},
        timeout=timeout,
    )
    checks.append(
        {
            "check": "unauthenticated_rejected",
            "ok": unauth_status == 401,
            "http_status": unauth_status,
        }
    )

    # 2. Initialize handshake
    init_status, _, init_body = poster(
        url,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "rwb-pit-e2e-verifier", "version": "1.0"},
            },
        },
        headers=auth_headers,
        timeout=timeout,
    )
    init_result = (init_body or {}).get("result") if isinstance(init_body, dict) else None
    checks.append(
        {
            "check": "mcp_initialize",
            "ok": init_status == 200 and isinstance(init_result, dict),
            "http_status": init_status,
            "protocol_version": (
                init_result.get("protocolVersion") if isinstance(init_result, dict) else None
            ),
        }
    )

    # 3. tools/list verifying all 6 rwb_pit_* tools are exposed and read-only
    list_status, _, list_body = poster(
        url,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        headers=auth_headers,
        timeout=timeout,
    )
    tools = (
        ((list_body or {}).get("result") or {}).get("tools", [])
        if isinstance(list_body, dict)
        else []
    )
    tool_by_name = {t.get("name"): t for t in tools if isinstance(t, dict)}
    missing_tools = [name for name in EXPECTED_PIT_TOOLS if name not in tool_by_name]
    non_readonly = [
        name
        for name in EXPECTED_PIT_TOOLS
        if name in tool_by_name
        and not bool((tool_by_name[name].get("annotations") or {}).get("readOnlyHint"))
    ]
    checks.append(
        {
            "check": "tools_list_6_pit_tools_readonly",
            "ok": list_status == 200 and not missing_tools and not non_readonly,
            "http_status": list_status,
            "missing_tools": missing_tools,
            "non_readonly_tools": non_readonly,
        }
    )

    # 4. Call all 6 rwb_pit_* tools
    tool_calls: tuple[tuple[str, dict[str, Any]], ...] = (
        ("rwb_pit_allocate", {}),
        ("rwb_pit_diagnose_stock", {"symbol": symbol}),
        ("rwb_pit_query_stock_waves", {"symbol": symbol, "limit_trend": 5, "limit_short": 5}),
        ("rwb_pit_pattern_probabilities", {"category": "bottom"}),
        ("rwb_pit_industry_cycles", {}),
        ("rwb_pit_wisdom_audit", {"source_type": "master", "limit": 5}),
    )
    leak_detected = False
    for idx, (tool_name, args) in enumerate(tool_calls, start=3):
        st, _, body = poster(
            url,
            {
                "jsonrpc": "2.0",
                "id": idx,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
            },
            headers=auth_headers,
            timeout=timeout,
        )
        serialized = json.dumps(body, ensure_ascii=False)
        if clean_pat in serialized:
            leak_detected = True
        result = (body or {}).get("result") if isinstance(body, dict) else None
        structured = result.get("structuredContent") if isinstance(result, dict) else None
        is_error = bool(result.get("isError")) if isinstance(result, dict) else True
        extra: dict[str, Any] = {}
        tool_ok = st == 200 and not is_error and isinstance(structured, dict)
        if isinstance(structured, dict):
            avail = structured.get("available") is True
            extra["available"] = avail
            tool_ok = tool_ok and avail
            if tool_name == "rwb_pit_diagnose_stock":
                found_ok = structured.get("found") is True
                has_res = isinstance(structured.get("seven_dim_resonance"), dict)
                has_era = isinstance(structured.get("wiki_era_slot"), dict)
                extra["found"] = found_ok
                extra["has_seven_dim_resonance"] = has_res
                extra["has_wiki_era_slot"] = has_era
                tool_ok = tool_ok and found_ok and has_res and has_era
            elif tool_name == "rwb_pit_query_stock_waves":
                extra["total_waves"] = structured.get("total_waves")
            elif tool_name == "rwb_pit_pattern_probabilities":
                extra["total"] = structured.get("total")
            elif tool_name == "rwb_pit_industry_cycles":
                extra["sw1_count"] = structured.get("sw1_count")
            elif tool_name == "rwb_pit_wisdom_audit":
                extra["total_matching"] = structured.get("total_matching")
        checks.append(
            {
                "check": f"tool:{tool_name}",
                "ok": tool_ok,
                "http_status": st,
                **extra,
            }
        )

    # 5. Invalid symbol graceful negative probe (must reject invalid symbol without 500 or PAT leak)
    bad_st, _, bad_body = poster(
        url,
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "rwb_pit_diagnose_stock", "arguments": {"symbol": "INVALID!@#"}},
        },
        headers=auth_headers,
        timeout=timeout,
    )
    if clean_pat in json.dumps(bad_body, ensure_ascii=False):
        leak_detected = True
    bad_rejected = False
    if bad_st in (400, 422):
        bad_rejected = True
    elif bad_st == 200 and isinstance(bad_body, dict):
        bad_res = bad_body.get("result")
        bad_struct = bad_res.get("structuredContent") if isinstance(bad_res, dict) else None
        bad_rejected = bool(
            "error" in bad_body
            or (isinstance(bad_res, dict) and bad_res.get("isError") is True)
            or (
                isinstance(bad_struct, dict)
                and (bad_struct.get("available") is False or bad_struct.get("found") is False)
            )
        )
    checks.append(
        {
            "check": "invalid_symbol_graceful",
            "ok": bad_rejected,
            "http_status": bad_st,
        }
    )
    checks.append({"check": "zero_pat_leakage", "ok": not leak_detected})

    all_ok = all(item["ok"] for item in checks)
    receipt = {
        "status": "PASS" if all_ok else "FAIL",
        "timestamp": now_iso,
        "target_url": url,
        "pat_prefix": mask_pat(clean_pat),
        "symbol": symbol,
        "passed": sum(1 for item in checks if item["ok"]),
        "total": len(checks),
        "checks": checks,
    }
    safe_json = _sanitize_text(json.dumps(receipt, ensure_ascii=False), clean_pat)
    return json.loads(safe_json)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sanitized read-only E2E verifier for /mcp/harness 6 rwb_pit_* tools."
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("RWB_HARNESS_URL", DEFAULT_HARNESS_URL),
        help="Target /mcp/harness endpoint URL",
    )
    parser.add_argument("--symbol", default="300308.SZ", help="Representative A-share symbol")
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP timeout seconds")
    args = parser.parse_args(argv)

    pat = os.environ.get("RWB_HARNESS_PAT", "").strip()
    receipt = run_verification(url=args.url, pat=pat, symbol=args.symbol, timeout=args.timeout)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    if receipt["status"] == "PASS":
        return 0
    if receipt["status"] == "MANUAL_REQUIRED":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
