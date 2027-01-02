#!/usr/bin/env python3
"""Local read-only CLI wrapper over the unified RWB MCP research tool registry.

Usage:
    python3 scripts/rwb_research_tool.py list
    python3 scripts/rwb_research_tool.py call rwb_query_ohlcv --args '{"symbol":"510300.SH"}'

Strictly read-only (``live_execution_enabled = 0``); shares 100% of tool definitions
and implementations with ``app.research_web.paperclip_embed.rwb_mcp``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.research_web.paperclip_embed.rwb_mcp import (
    LIVE_EXECUTION_ENABLED,
    execute_mcp_tool,
    list_mcp_tools,
)

log = logging.getLogger(__name__)


def _emit_json(payload: dict[str, Any], *, compact: bool = False) -> None:
    if compact:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    else:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rwb_research_tool.py",
        description="RWB 本机只读投研工具 CLI（与 Streamable HTTP MCP 100% 共享注册表）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="列出全部已注册的只读投研工具及 JSON Schema")
    list_cmd.add_argument("--compact", action="store_true", help="输出单行紧凑 JSON")

    call_cmd = sub.add_parser("call", help="调用指定只读投研工具并输出结构化 JSON")
    call_cmd.add_argument("tool_name", help="工具名，如 rwb_query_ohlcv")
    call_cmd.add_argument(
        "--args",
        default="{}",
        help="JSON 对象格式的工具参数（默认 '{}'）",
    )
    call_cmd.add_argument("--compact", action="store_true", help="输出单行紧凑 JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    parser = _build_parser()
    ns = parser.parse_args(argv)

    if ns.command == "list":
        tools = list_mcp_tools()
        _emit_json(
            {
                "ok": True,
                "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                "count": len(tools),
                "tools": tools,
            },
            compact=ns.compact,
        )
        return 0

    if ns.command == "call":
        try:
            parsed_args = json.loads(ns.args) if ns.args else {}
        except ValueError as exc:
            log.warning("cli_args_json_invalid tool=%s err=%s", ns.tool_name, exc)
            _emit_json(
                {
                    "ok": False,
                    "available": False,
                    "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                    "error": f"--args 不是合法 JSON：{exc}",
                },
                compact=ns.compact,
            )
            return 1

        if not isinstance(parsed_args, dict):
            _emit_json(
                {
                    "ok": False,
                    "available": False,
                    "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                    "error": '--args 必须为 JSON 对象（例如 \'{"symbol":"510300.SH"}\'）',
                },
                compact=ns.compact,
            )
            return 1

        try:
            result = execute_mcp_tool(ns.tool_name, parsed_args)
        except (KeyError, ValueError, TypeError) as exc:
            log.warning("cli_tool_call_rejected tool=%s err=%s", ns.tool_name, exc)
            _emit_json(
                {
                    "ok": False,
                    "available": False,
                    "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                    "error": str(exc),
                },
                compact=ns.compact,
            )
            return 1
        except (OSError, RuntimeError) as exc:
            log.warning("cli_tool_call_failed tool=%s err=%s", ns.tool_name, type(exc).__name__)
            _emit_json(
                {
                    "ok": False,
                    "available": False,
                    "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                    "error": f"工具执行失败（{type(exc).__name__}）",
                },
                compact=ns.compact,
            )
            return 1

        _emit_json(result, compact=ns.compact)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
