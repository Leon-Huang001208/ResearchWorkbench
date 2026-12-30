#!/usr/bin/env python3
"""Server-side operator CLI for RSI real-PDF extraction grants (never exposed to browser)."""

import argparse
import json
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.research_web.research_rsi.grants import (
    grant_extraction,
    list_grants,
    revoke_extraction,
)
from app.research_web.store import Store, StoreError


def _resolve_store_root(raw: str | None) -> Path:
    candidate = (raw or os.environ.get("RESEARCH_DATA_HOME") or "").strip()
    if not candidate:
        raise StoreError(
            "必须通过 --store-root 或 RESEARCH_DATA_HOME 显式指定数据根目录",
            "store_root_required",
            422,
        )
    root = Path(candidate).expanduser().resolve()
    if not root.exists():
        raise StoreError(f"数据根目录不存在: {root}", "store_root_missing", 404)
    if not root.is_dir():
        raise StoreError(f"数据根路径不是目录: {root}", "store_root_invalid", 422)
    return root


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--store-root",
        default=None,
        help="Research Web Store 数据根目录（也可通过 RESEARCH_DATA_HOME 传入）",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="输出 JSON 格式")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rsi_grants.py",
        description="Manage server-side RSI model extraction grants in research_rsi_grants.json.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_grant = sub.add_parser("grant", help="授予指定账号与版本原件的 AI 提取权限")
    _add_common_flags(p_grant)
    p_grant.add_argument("--owner", required=True, help="账号标识（不可为 local_primary）")
    p_grant.add_argument("--version", required=True, help="原件 SHA-256（64 位小写十六进制）")
    p_grant.add_argument("--source-id", default=None, help="来源标识，默认 upload:<version>")
    p_grant.add_argument("--recipient", required=True, help="模型端点 URL（与轻量模型解析一致）")
    p_grant.add_argument("--model", required=True, help="模型标识")
    p_grant.add_argument("--preference-version", required=True, help="授权偏好版本")
    p_grant.add_argument("--expires-at", required=True, help="带时区的未来 ISO-8601 到期时间")
    p_grant.add_argument("--free", action="store_true", help="显式免费调用（与付费限额互斥）")
    p_grant.add_argument("--limit", type=int, default=None, help="账号总额度（整数分）")
    p_grant.add_argument("--upper-bound", type=int, default=None, help="单次计费上界（整数分）")
    p_grant.add_argument("--fixed-charge", type=int, default=None, help="单次固定费用（整数分）")
    p_grant.add_argument("--failure-charge", type=int, default=None, help="失败结算费用（整数分）")
    p_grant.add_argument("--note", default="", help="可选操作员备注")
    p_grant.add_argument(
        "--require-upload",
        action="store_true",
        help="要求该账号已先上传匹配版本的原件",
    )

    p_revoke = sub.add_parser("revoke", help="撤销指定账号与版本的 AI 提取授权")
    _add_common_flags(p_revoke)
    p_revoke.add_argument("--owner", required=True, help="账号标识")
    p_revoke.add_argument("--version", required=True, help="原件 SHA-256")
    p_revoke.add_argument("--source-id", default=None, help="来源标识，默认 upload:<version>")
    p_revoke.add_argument("--reason", default="", help="可选撤权原因")

    p_list = sub.add_parser("list", help="列出当前提取授权")
    _add_common_flags(p_list)
    p_list.add_argument("--owner", default=None, help="按账号过滤")
    p_list.add_argument("--include-revoked", action="store_true", help="包含已撤销记录")
    return parser


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if "items" in payload:
        items = payload["items"]
        if not items:
            print("No matching RSI extraction grants.")
            return
        for row in items:
            grant = row["grant"]
            billing = (
                "free"
                if grant.get("free") is True
                else (
                    f"paid(limit={grant.get('limit')}, upper_bound={grant.get('upper_bound')}, "
                    f"fixed={grant.get('fixed_charge')}, fail={grant.get('failure_charge')})"
                )
            )
            state = "active" if row["active"] else ("expired" if row["expired"] else "revoked")
            print(
                f"{row['owner']} {row['source_id']} [{state}] "
                f"model={grant.get('model')} recipient={grant.get('recipient')} "
                f"expires={grant.get('expires_at')} {billing}"
            )
        return
    action = payload.get("action", "ok")
    print(f"{action}: owner={payload['owner']} source_id={payload['source_id']}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            root = _resolve_store_root(args.store_root)
            store = Store(root)
            if args.command == "grant":
                result = grant_extraction(
                    store,
                    owner=args.owner,
                    version=args.version,
                    source_id=args.source_id,
                    recipient=args.recipient,
                    model=args.model,
                    preference_version=args.preference_version,
                    expires_at=args.expires_at,
                    free=args.free,
                    limit=args.limit,
                    upper_bound=args.upper_bound,
                    fixed_charge=args.fixed_charge,
                    failure_charge=args.failure_charge,
                    note=args.note,
                    require_upload=args.require_upload,
                )
                payload = {"ok": True, "action": "grant", **result}
            elif args.command == "revoke":
                result = revoke_extraction(
                    store,
                    owner=args.owner,
                    version=args.version,
                    source_id=args.source_id,
                    reason=args.reason,
                )
                payload = {"ok": True, "action": "revoke", **result}
            elif args.command == "list":
                items = list_grants(
                    store,
                    owner=args.owner,
                    include_revoked=args.include_revoked,
                )
                payload = {"ok": True, "items": items}
            else:
                raise StoreError("未知子命令", "invalid_command", 422)
        _emit(payload, args.as_json)
        return 0
    except StoreError as exc:
        if getattr(args, "as_json", False):
            print(
                json.dumps(
                    {"ok": False, "error": {"code": exc.code, "message": str(exc)}},
                    ensure_ascii=False,
                    indent=2,
                ),
                file=sys.stderr,
            )
        else:
            print(f"error[{exc.code}]: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
