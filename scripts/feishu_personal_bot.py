#!/usr/bin/env python3
"""V3-D.1: Feishu Official WebSocket (pbbp2) Personal Bidirectional Research Bot.

Features:
- Zero new dependencies: reuses `websockets` (17.1), `httpx`, `asyncio`, and a pure-stdlib
  protobuf wire codec for Feishu `pbbp2.Frame` / `pbbp2.Header`.
- Strict credential hygiene: reads `~/.research-workbench/secrets/feishu_app.json`
  (verifying regular file & `0600` permissions; overrideable via `RWB_FEISHU_CONFIG_PATH` /
  `--config`), never logs or prints `app_secret` or tenant tokens.
- Strict Owner-Only & P2P Gate: verifies `chat_type == "p2p"` and
  `event.sender.sender_id.open_id == bound_open_id` before parsing or executing any command;
  non-owner or non-p2p messages are rejected & ignored.
- Strict `/rwb <action>` Namespace Isolation (zero collision with `/chief`, `/任务`, or chat):
  - Text messages not starting with `/rwb` are silently ignored (zero reply, zero intake).
  - Unknown `/rwb <action>` or malformed arguments fail closed with an explicit error code and
    usage hint.
  - Direct PDF file attachments in owner P2P chat route straight to `research_intake`.
  - Bilingual actions:
    1. `/rwb stock|查 <代码/简称>` — PIT 7-dim diagnosis (`8088` HTTP + `pit_diagnose_stock` fallback).
    2. `/rwb brief|周报` — Weekly macro allocation & dynamic evergreen frameworks.
    3. `/rwb positions|持仓`, `/rwb buy|买 <标的> <价> [--stop|止损 <价>]`,
       `/rwb stop|改止损 <标的> <价>`, `/rwb sell|卖 <标的> [价]` — Trade journal CRUD.
    4. `/rwb intake|入库 <链接或正文>` (or direct PDF file) — Hot-folder intake into Research Wiki.
    5. `/rwb` / `/rwb help|帮助` — Command menu.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import math
import os
import re
import sqlite3
import stat
import sys
import tempfile
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import websockets

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.research_web.llm_wiki.graph_schema import utc_today_str
from app.research_web.llm_wiki.graph_vault import verify_workdisk_volume_uuid
from app.research_web.mcp_facade.pit_research_bridge import (
    pit_allocate,
    pit_diagnose_stock,
    pit_dynamic_frameworks,
)
from app.research_web.research_skills.intake_pipeline import HotFolderIntakePipeline
from core.observability import get_logger
from research_engine import resolve_research_lake_root
from research_engine.backtest.trade_journal import (
    TradeDecisionJournal,
    TradeDecisionRecord,
)
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    normalize_canonical_symbol,
)

log = get_logger(__name__)

DEFAULT_FEISHU_CONFIG_PATH = Path.home() / ".research-workbench" / "secrets" / "feishu_app.json"
DEFAULT_WIKI_ROOT = Path("/Volumes/WorkDisk/Data/RWB/research-wiki")
DEFAULT_API_BASE_URL = "http://127.0.0.1:8088"
FEISHU_WS_ENDPOINT_URL = "https://open.feishu.cn/callback/ws/endpoint"
FEISHU_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
FEISHU_API_BASE_URL = "https://open.feishu.cn/open-apis"

COMMAND_NAMESPACE = "/rwb"
MAX_MESSAGE_TEXT_LENGTH = 16_000

_CODE_6_RE = re.compile(
    r"(?<!\d)(60\d{4}|688\d{3}|00\d{4}|30\d{4}|92\d{4})(?:\.(?:SH|SZ|BJ))?(?!\d)", re.IGNORECASE
)
_URL_RE = re.compile(r"https?://[^\s<>\"'）】]+", re.IGNORECASE)
_CONTROL_CHAR_RE = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")
_ACTION_SPLIT_RE = re.compile(r"^(\S+)(?:[\s]+([\s\S]*))?$")
_INLINE_STOP_RE = re.compile(r"^(?:--stop|-s|止损价|止损)[=:](.+)$", re.IGNORECASE)

_ACTION_ALIASES: dict[str, str] = {
    "help": "help",
    "h": "help",
    "?": "help",
    "帮助": "help",
    "菜单": "help",
    "指令": "help",
    "stock": "stock",
    "s": "stock",
    "查": "stock",
    "查询": "stock",
    "个股": "stock",
    "诊断": "stock",
    "brief": "brief",
    "alloc": "brief",
    "allocation": "brief",
    "周报": "brief",
    "配置": "brief",
    "仓位": "brief",
    "框架": "brief",
    "土壤": "brief",
    "positions": "positions",
    "pos": "positions",
    "journal": "positions",
    "list": "positions",
    "持仓": "positions",
    "账本": "positions",
    "我的持仓": "positions",
    "buy": "buy",
    "b": "buy",
    "买": "buy",
    "买入": "buy",
    "建仓": "buy",
    "stop": "stop",
    "sl": "stop",
    "改止损": "stop",
    "止损": "stop",
    "调整止损": "stop",
    "更新止损": "stop",
    "sell": "sell",
    "卖": "sell",
    "卖出": "sell",
    "平仓": "sell",
    "intake": "intake",
    "in": "intake",
    "入库": "intake",
    "研报": "intake",
    "收集": "intake",
}

_STOP_FLAG_TOKENS = {"--stop", "-s", "止损", "止损价"}

RWB_HELP_TEXT = (
    "【RWB 个人投研助手指令（固定 `/rwb <动作>` 前缀）】\n"
    "1. 个股诊断：`/rwb stock 300308` 或 `/rwb 查 中际旭创`\n"
    "2. 周报/配置/框架：`/rwb brief` 或 `/rwb 周报`\n"
    "3. 查看持仓：`/rwb positions` 或 `/rwb 持仓`\n"
    "4. 买入建仓：`/rwb buy 300308 120 --stop 108` 或 `/rwb 买 300308 120 止损 108`\n"
    "5. 修改止损：`/rwb stop 600519 1450` 或 `/rwb 改止损 600519 1450`\n"
    "6. 卖出平仓：`/rwb sell 600519 1580` 或 `/rwb 卖 600519`\n"
    "7. 研报入库：`/rwb intake <链接或研报正文>` 或直接发送 PDF 文件\n"
    "8. 查看帮助：`/rwb` 或 `/rwb help`\n"
    "提示：非 `/rwb` 开头的普通聊天或 `/chief` 等其他指令会被静默忽略。"
)


# ---------------------------------------------------------------------------
# Pure-stdlib Protobuf Wire Codec for Feishu `pbbp2.Frame`
# ---------------------------------------------------------------------------


def _encode_varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _decode_varint(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    pos = offset
    length = len(data)
    while pos < length:
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7
        if shift >= 70:
            raise ValueError("protobuf_varint_overflow")
    raise ValueError("protobuf_truncated_varint")


def _encode_len_field(field_num: int, raw: bytes) -> bytes:
    tag = _encode_varint((field_num << 3) | 2)
    return tag + _encode_varint(len(raw)) + raw


def _encode_varint_field(field_num: int, value: int) -> bytes:
    tag = _encode_varint((field_num << 3) | 0)
    return tag + _encode_varint(value)


def _skip_field(data: bytes, offset: int, wire_type: int) -> int:
    if wire_type == 0:
        _, new_offset = _decode_varint(data, offset)
        return new_offset
    if wire_type == 1:
        if offset + 8 > len(data):
            raise ValueError("protobuf_truncated_fixed64")
        return offset + 8
    if wire_type == 2:
        size, pos = _decode_varint(data, offset)
        if pos + size > len(data):
            raise ValueError("protobuf_truncated_length_delimited")
        return pos + size
    if wire_type == 5:
        if offset + 4 > len(data):
            raise ValueError("protobuf_truncated_fixed32")
        return offset + 4
    raise ValueError(f"protobuf_unsupported_wire_type:{wire_type}")


def _to_int32(val: int) -> int:
    val32 = val & 0xFFFFFFFF
    return val32 - 0x100000000 if val32 & 0x80000000 else val32


@dataclass(frozen=True)
class Pbbp2Header:
    key: str
    value: str

    def encode(self) -> bytes:
        buf = bytearray()
        if self.key:
            buf.extend(_encode_len_field(1, self.key.encode("utf-8")))
        if self.value:
            buf.extend(_encode_len_field(2, self.value.encode("utf-8")))
        return bytes(buf)

    @classmethod
    def decode(cls, data: bytes) -> Pbbp2Header:
        key = ""
        value = ""
        pos = 0
        end = len(data)
        while pos < end:
            tag, pos = _decode_varint(data, pos)
            field_num = tag >> 3
            wire_type = tag & 0x07
            if field_num == 1 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_header_key")
                key = data[pos : pos + size].decode("utf-8")
                pos += size
            elif field_num == 2 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_header_value")
                value = data[pos : pos + size].decode("utf-8")
                pos += size
            else:
                pos = _skip_field(data, pos, wire_type)
        return cls(key=key, value=value)


@dataclass
class Pbbp2Frame:
    seq_id: int = 0
    log_id: int = 0
    service: int = 0
    method: int = 0
    headers: list[Pbbp2Header] = field(default_factory=list)
    payload_encoding: str = ""
    payload_type: str = ""
    payload: bytes = b""
    log_id_new: str = ""

    def header_map(self) -> dict[str, str]:
        return {h.key: h.value for h in self.headers}

    def get_header(self, key: str, default: str = "") -> str:
        for h in self.headers:
            if h.key == key:
                return h.value
        return default

    def encode(self) -> bytes:
        buf = bytearray()
        if self.seq_id:
            buf.extend(_encode_varint_field(1, self.seq_id))
        if self.log_id:
            buf.extend(_encode_varint_field(2, self.log_id))
        if self.service:
            buf.extend(_encode_varint_field(3, self.service))
        if self.method:
            buf.extend(_encode_varint_field(4, self.method))
        for hdr in self.headers:
            buf.extend(_encode_len_field(5, hdr.encode()))
        if self.payload_encoding:
            buf.extend(_encode_len_field(6, self.payload_encoding.encode("utf-8")))
        if self.payload_type:
            buf.extend(_encode_len_field(7, self.payload_type.encode("utf-8")))
        if self.payload:
            buf.extend(_encode_len_field(8, self.payload))
        if self.log_id_new:
            buf.extend(_encode_len_field(9, self.log_id_new.encode("utf-8")))
        return bytes(buf)

    @classmethod
    def decode(cls, data: bytes) -> Pbbp2Frame:
        frame = cls()
        pos = 0
        end = len(data)
        while pos < end:
            tag, pos = _decode_varint(data, pos)
            field_num = tag >> 3
            wire_type = tag & 0x07
            if field_num == 1 and wire_type == 0:
                frame.seq_id, pos = _decode_varint(data, pos)
            elif field_num == 2 and wire_type == 0:
                frame.log_id, pos = _decode_varint(data, pos)
            elif field_num == 3 and wire_type == 0:
                val, pos = _decode_varint(data, pos)
                frame.service = _to_int32(val)
            elif field_num == 4 and wire_type == 0:
                val, pos = _decode_varint(data, pos)
                frame.method = _to_int32(val)
            elif field_num == 5 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_header")
                frame.headers.append(Pbbp2Header.decode(data[pos : pos + size]))
                pos += size
            elif field_num == 6 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_payload_encoding")
                frame.payload_encoding = data[pos : pos + size].decode("utf-8")
                pos += size
            elif field_num == 7 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_payload_type")
                frame.payload_type = data[pos : pos + size].decode("utf-8")
                pos += size
            elif field_num == 8 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_payload")
                frame.payload = data[pos : pos + size]
                pos += size
            elif field_num == 9 and wire_type == 2:
                size, pos = _decode_varint(data, pos)
                if pos + size > end:
                    raise ValueError("protobuf_truncated_log_id_new")
                frame.log_id_new = data[pos : pos + size].decode("utf-8")
                pos += size
            else:
                pos = _skip_field(data, pos, wire_type)
        return frame


def build_ping_frame(service_id: int = 0, seq_id: int = 0) -> Pbbp2Frame:
    return Pbbp2Frame(
        seq_id=seq_id,
        service=service_id,
        method=0,
        headers=[Pbbp2Header(key="type", value="ping")],
    )


def build_ack_frame(
    req_frame: Pbbp2Frame,
    *,
    code: int = 200,
    biz_rt_ms: int = 0,
    data: dict[str, Any] | None = None,
) -> Pbbp2Frame:
    headers = [h for h in req_frame.headers if h.key != "biz_rt"]
    headers.append(Pbbp2Header(key="biz_rt", value=str(max(0, int(biz_rt_ms)))))
    body: dict[str, Any] = {"code": int(code)}
    if data is not None:
        body["headers"] = {}
        body["data"] = base64.b64encode(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
    payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
    return Pbbp2Frame(
        seq_id=req_frame.seq_id,
        log_id=req_frame.log_id,
        service=req_frame.service,
        method=req_frame.method,
        headers=headers,
        payload_type="application/json",
        payload=payload,
        log_id_new=req_frame.log_id_new,
    )


# ---------------------------------------------------------------------------
# Credential & Config Management (Strict Regular File & 0600 Hygiene)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FeishuBotConfig:
    app_id: str
    app_secret: str
    receive_id: str
    receive_id_type: str
    bound_open_id: str
    config_path: Path
    file_mode: str

    def __repr__(self) -> str:
        return (
            f"FeishuBotConfig(config_path={self.config_path!r}, "
            f"receive_id_type={self.receive_id_type!r}, "
            f"file_mode={self.file_mode!r}, app_secret='***')"
        )

    def redacted_summary(self) -> dict[str, Any]:
        return {
            "config_path": str(self.config_path),
            "is_regular_file": True,
            "file_mode": self.file_mode,
            "has_app_id": bool(self.app_id),
            "has_app_secret": bool(self.app_secret),
            "receive_id_type": self.receive_id_type,
            "has_bound_open_id": bool(self.bound_open_id),
        }


def resolve_feishu_config_path(explicit: Path | str | None = None) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser()
    env_path = os.environ.get("RWB_FEISHU_CONFIG_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_FEISHU_CONFIG_PATH


def load_feishu_config(
    config_path: Path | str | None = None,
    *,
    require_0600: bool = True,
) -> FeishuBotConfig:
    """Load Feishu bot config safely without exposing secret values in exceptions or logs."""
    path = resolve_feishu_config_path(config_path)
    try:
        st = os.lstat(path)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"feishu_config_not_found:{path}") from exc
    except OSError as exc:
        raise PermissionError(f"feishu_config_stat_failed:{path}") from exc

    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise PermissionError(f"feishu_config_must_be_regular_file:{path}")

    mode = stat.S_IMODE(st.st_mode)
    if require_0600 and mode != 0o600:
        raise PermissionError(f"feishu_config_requires_0600_mode:{oct(mode)}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"feishu_config_invalid_json:{path}") from exc

    if not isinstance(raw, dict):
        raise TypeError("feishu_config_root_must_be_object")

    app_id = str(raw.get("app_id") or "").strip()
    app_secret = str(raw.get("app_secret") or "").strip()
    receive_id = str(raw.get("receive_id") or "").strip()
    receive_id_type = str(raw.get("receive_id_type") or "").strip()
    if not app_id or not app_secret or not receive_id or not receive_id_type:
        raise ValueError("feishu_config_missing_required_keys")

    if receive_id_type == "open_id":
        bound_open_id = receive_id
    else:
        bound_open_id = str(raw.get("owner_open_id") or "").strip()
    if not bound_open_id:
        raise ValueError("feishu_config_missing_bound_open_id")

    return FeishuBotConfig(
        app_id=app_id,
        app_secret=app_secret,
        receive_id=receive_id,
        receive_id_type=receive_id_type,
        bound_open_id=bound_open_id,
        config_path=path,
        file_mode=oct(mode),
    )


# ---------------------------------------------------------------------------
# Strict Owner-Only Authorization Gate & Deduplication
# ---------------------------------------------------------------------------


def extract_sender_open_id(event_payload: dict[str, Any]) -> str:
    if not isinstance(event_payload, dict):
        return ""
    event = event_payload.get("event")
    if isinstance(event, dict):
        sender = event.get("sender")
        if isinstance(sender, dict):
            sender_id = sender.get("sender_id")
            if isinstance(sender_id, dict) and sender_id.get("open_id"):
                return str(sender_id.get("open_id") or "").strip()
        operator = event.get("operator")
        if isinstance(operator, dict) and operator.get("open_id"):
            return str(operator.get("open_id") or "").strip()
    sender = event_payload.get("sender")
    if isinstance(sender, dict):
        sender_id = sender.get("sender_id")
        if isinstance(sender_id, dict):
            return str(sender_id.get("open_id") or "").strip()
    return ""


def is_authorized_owner(event_payload: dict[str, Any], bound_open_id: str) -> bool:
    """Fail-closed constant-time verification that sender open_id equals bound_open_id."""
    expected = str(bound_open_id or "").strip()
    actual = extract_sender_open_id(event_payload)
    if not expected or not actual:
        return False
    return hmac.compare_digest(actual, expected)


class BoundedIdCache:
    """Bounded FIFO deduplication set for Feishu event_id / message_id."""

    def __init__(self, max_size: int = 2048) -> None:
        self._max_size = max(16, int(max_size))
        self._order: deque[str] = deque()
        self._items: set[str] = set()

    def seen_or_add(self, item_id: str) -> bool:
        key = str(item_id or "").strip()
        if not key:
            return False
        if key in self._items:
            return True
        if len(self._order) >= self._max_size:
            oldest = self._order.popleft()
            self._items.discard(oldest)
        self._order.append(key)
        self._items.add(key)
        return False


# ---------------------------------------------------------------------------
# Strict `/rwb <action>` Command Parsing & Handlers
# ---------------------------------------------------------------------------


def _resolve_symbol_from_token(token: str, db_path: Path) -> str | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    m_code = _CODE_6_RE.search(raw)
    if m_code:
        try:
            return normalize_canonical_symbol(m_code.group(0))
        except ValueError:
            return None

    # Lookup by Chinese name in research.sqlite3 (`dim_assets` or `stock_universe`)
    if db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                for sql in (
                    "SELECT symbol FROM dim_assets WHERE asset_type='stock' AND name = ? LIMIT 1",
                    "SELECT symbol FROM stock_universe WHERE name = ? LIMIT 1",
                    "SELECT symbol FROM dim_assets WHERE asset_type='stock' AND name LIKE ? ORDER BY length(name) ASC LIMIT 1",
                ):
                    param = raw if "LIKE" not in sql else f"%{raw}%"
                    try:
                        row = conn.execute(sql, (param,)).fetchone()
                    except sqlite3.Error:
                        continue
                    if row and row[0]:
                        return str(row[0])
        except sqlite3.Error as exc:
            log.warning("feishu_symbol_lookup_failed", error=str(exc))
    return None


def _parse_positive_float(token: str) -> float | None:
    normalized = unicodedata.normalize("NFKC", str(token or "")).strip()
    if not normalized:
        return None
    try:
        value = float(normalized)
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


@dataclass(frozen=True)
class ParsedCommand:
    intent: str  # stock_diagnose | allocation_brief | journal_buy | journal_sell | journal_update_stop | journal_list | research_intake | help | invalid_command | ignored
    raw_text: str
    action: str = ""
    symbol: str = ""
    price: float | None = None
    stop_loss_price: float | None = None
    intake_kind: str = ""  # url | text | pdf
    content_text: str = ""
    error_code: str = ""
    error_message: str = ""


def _invalid_command(
    raw_text: str,
    *,
    action: str = "",
    error_code: str,
    error_message: str,
) -> ParsedCommand:
    return ParsedCommand(
        intent="invalid_command",
        raw_text=raw_text,
        action=action,
        error_code=error_code,
        error_message=error_message,
    )


def parse_bot_command(
    text: str,
    *,
    db_path: Path,
    has_pdf_attachment: bool = False,
) -> ParsedCommand:
    raw_input = str(text or "")
    raw_stripped = raw_input.strip()

    if has_pdf_attachment:
        return ParsedCommand(
            intent="research_intake",
            raw_text=raw_stripped,
            action="intake",
            intake_kind="pdf",
            content_text=raw_stripped,
        )

    if not raw_stripped:
        return ParsedCommand(intent="ignored", raw_text="")

    # Normalize leading command prefix (supports full-width `／rwb` & case-insensitive `/RWB`)
    # while keeping the remaining payload verbatim for URLs/research notes.
    trimmed_orig = raw_input.lstrip()
    prefix_nfkc = unicodedata.normalize("NFKC", trimmed_orig[: len(COMMAND_NAMESPACE)]).lower()
    has_prefix_boundary = len(trimmed_orig) == len(COMMAND_NAMESPACE) or (
        len(trimmed_orig) > len(COMMAND_NAMESPACE)
        and trimmed_orig[len(COMMAND_NAMESPACE)].isspace()
    )
    if prefix_nfkc != COMMAND_NAMESPACE or not has_prefix_boundary:
        return ParsedCommand(intent="ignored", raw_text=raw_stripped)

    if len(raw_input) > MAX_MESSAGE_TEXT_LENGTH:
        return _invalid_command(
            raw_stripped[:200],
            error_code="RWB_FEISHU_MESSAGE_TOO_LONG",
            error_message=f"指令长度超过上限（最多 {MAX_MESSAGE_TEXT_LENGTH} 字符）。",
        )
    if _CONTROL_CHAR_RE.search(raw_input):
        return _invalid_command(
            raw_stripped[:200],
            error_code="RWB_FEISHU_CONTROL_CHAR_REJECTED",
            error_message="指令包含非法控制字符，已拒绝执行。",
        )

    rest = trimmed_orig[len(COMMAND_NAMESPACE) :].strip()
    if not rest:
        return ParsedCommand(intent="help", raw_text=raw_stripped, action="help")

    m_action = _ACTION_SPLIT_RE.match(rest)
    if not m_action:
        return ParsedCommand(intent="help", raw_text=raw_stripped, action="help")

    raw_action = m_action.group(1)
    body = (m_action.group(2) or "").strip()
    action_key = unicodedata.normalize("NFKC", raw_action).lower()
    canonical = _ACTION_ALIASES.get(action_key)

    if canonical is None:
        return _invalid_command(
            raw_stripped,
            action=action_key,
            error_code="RWB_COMMAND_UNKNOWN_ACTION",
            error_message=(
                f"未知动作 `{raw_action}`。\n"
                "可用动作：`stock/查`、`brief/周报`、`positions/持仓`、`buy/买`、`stop/改止损`、`sell/卖`、`intake/入库`、`help/帮助`。"
            ),
        )

    if canonical == "help":
        return ParsedCommand(intent="help", raw_text=raw_stripped, action="help")

    if canonical == "brief":
        if body:
            return _invalid_command(
                raw_stripped,
                action="brief",
                error_code="RWB_COMMAND_UNEXPECTED_ARGS",
                error_message="`/rwb brief` 不接受额外参数。示例：`/rwb brief` 或 `/rwb 周报`。",
            )
        return ParsedCommand(intent="allocation_brief", raw_text=raw_stripped, action="brief")

    if canonical == "positions":
        if body:
            return _invalid_command(
                raw_stripped,
                action="positions",
                error_code="RWB_COMMAND_UNEXPECTED_ARGS",
                error_message="`/rwb positions` 不接受额外参数。示例：`/rwb positions` 或 `/rwb 持仓`。",
            )
        return ParsedCommand(intent="journal_list", raw_text=raw_stripped, action="positions")

    if canonical == "stock":
        tokens = body.split()
        if not tokens:
            return _invalid_command(
                raw_stripped,
                action="stock",
                error_code="RWB_COMMAND_MISSING_ARG",
                error_message="缺少股票代码或简称。示例：`/rwb stock 300308` 或 `/rwb 查 中际旭创`。",
            )
        if len(tokens) > 1:
            return _invalid_command(
                raw_stripped,
                action="stock",
                error_code="RWB_COMMAND_INVALID_ARGS",
                error_message="`/rwb stock` 仅接受单个股票代码或简称。示例：`/rwb stock 300308`。",
            )
        sym = _resolve_symbol_from_token(tokens[0], db_path)
        if not sym:
            return _invalid_command(
                raw_stripped,
                action="stock",
                error_code="RWB_SYMBOL_NOT_FOUND",
                error_message=f"未识别到 A 股标的 `{tokens[0]}`，请使用 6 位代码或标准简称（如 `/rwb stock 300308`）。",
            )
        return ParsedCommand(
            intent="stock_diagnose",
            raw_text=raw_stripped,
            action="stock",
            symbol=sym,
        )

    if canonical == "buy":
        tokens = body.split()
        if len(tokens) < 2:
            return _invalid_command(
                raw_stripped,
                action="buy",
                error_code="RWB_COMMAND_MISSING_ARG",
                error_message=(
                    "参数不足。用法：`/rwb buy <代码或简称> <买入价> [--stop <止损价>]`\n"
                    "示例：`/rwb buy 300308 120 --stop 108` 或 `/rwb 买 300308 120 止损 108`。"
                ),
            )
        sym = _resolve_symbol_from_token(tokens[0], db_path)
        if not sym:
            return _invalid_command(
                raw_stripped,
                action="buy",
                error_code="RWB_SYMBOL_NOT_FOUND",
                error_message=f"未识别到 A 股标的 `{tokens[0]}`。示例：`/rwb buy 300308 120 --stop 108`。",
            )
        price = _parse_positive_float(tokens[1])
        if price is None:
            return _invalid_command(
                raw_stripped,
                action="buy",
                error_code="RWB_INVALID_PRICE",
                error_message="买入价格必须为大于 0 的数字。示例：`/rwb buy 300308 120 --stop 108`。",
            )
        stop_loss_price: float | None = None
        extra = tokens[2:]
        if len(extra) == 1:
            m_inline = _INLINE_STOP_RE.match(unicodedata.normalize("NFKC", extra[0]))
            if not m_inline:
                return _invalid_command(
                    raw_stripped,
                    action="buy",
                    error_code="RWB_COMMAND_INVALID_ARGS",
                    error_message=(
                        f"无法解析附加参数 `{extra[0]}`。用法：`/rwb buy 300308 120 --stop 108` "
                        "或 `/rwb 买 300308 120 止损 108`。"
                    ),
                )
            stop_loss_price = _parse_positive_float(m_inline.group(1))
            if stop_loss_price is None:
                return _invalid_command(
                    raw_stripped,
                    action="buy",
                    error_code="RWB_INVALID_STOP_PRICE",
                    error_message="止损价必须为大于 0 的数字。示例：`/rwb buy 300308 120 --stop 108`。",
                )
        elif len(extra) == 2:
            flag_norm = unicodedata.normalize("NFKC", extra[0]).lower()
            if flag_norm not in _STOP_FLAG_TOKENS:
                return _invalid_command(
                    raw_stripped,
                    action="buy",
                    error_code="RWB_COMMAND_INVALID_ARGS",
                    error_message=(
                        f"不支持的选项 `{extra[0]}`，止损请使用 `--stop` 或 `止损`。"
                        "示例：`/rwb buy 300308 120 --stop 108`。"
                    ),
                )
            stop_loss_price = _parse_positive_float(extra[1])
            if stop_loss_price is None:
                return _invalid_command(
                    raw_stripped,
                    action="buy",
                    error_code="RWB_INVALID_STOP_PRICE",
                    error_message="止损价必须为大于 0 的数字。示例：`/rwb buy 300308 120 --stop 108`。",
                )
        elif len(extra) > 2:
            return _invalid_command(
                raw_stripped,
                action="buy",
                error_code="RWB_COMMAND_INVALID_ARGS",
                error_message="`/rwb buy` 参数过多。示例：`/rwb buy 300308 120 --stop 108`。",
            )
        return ParsedCommand(
            intent="journal_buy",
            raw_text=raw_stripped,
            action="buy",
            symbol=sym,
            price=price,
            stop_loss_price=stop_loss_price,
        )

    if canonical == "stop":
        tokens = body.split()
        if len(tokens) != 2:
            return _invalid_command(
                raw_stripped,
                action="stop",
                error_code="RWB_COMMAND_INVALID_ARGS",
                error_message="用法：`/rwb stop <代码或简称> <新止损价>`（或 `/rwb 改止损 600519 1450`）。",
            )
        sym = _resolve_symbol_from_token(tokens[0], db_path)
        if not sym:
            return _invalid_command(
                raw_stripped,
                action="stop",
                error_code="RWB_SYMBOL_NOT_FOUND",
                error_message=f"未识别到 A 股标的 `{tokens[0]}`。示例：`/rwb stop 600519 1450`。",
            )
        stop_price = _parse_positive_float(tokens[1])
        if stop_price is None:
            return _invalid_command(
                raw_stripped,
                action="stop",
                error_code="RWB_INVALID_STOP_PRICE",
                error_message="止损价必须为大于 0 的数字。示例：`/rwb stop 600519 1450`。",
            )
        return ParsedCommand(
            intent="journal_update_stop",
            raw_text=raw_stripped,
            action="stop",
            symbol=sym,
            stop_loss_price=stop_price,
        )

    if canonical == "sell":
        tokens = body.split()
        if len(tokens) not in {1, 2}:
            return _invalid_command(
                raw_stripped,
                action="sell",
                error_code="RWB_COMMAND_INVALID_ARGS",
                error_message="用法：`/rwb sell <代码或简称> [卖出价]`（或 `/rwb 卖 600519 1580`）。",
            )
        sym = _resolve_symbol_from_token(tokens[0], db_path)
        if not sym:
            return _invalid_command(
                raw_stripped,
                action="sell",
                error_code="RWB_SYMBOL_NOT_FOUND",
                error_message=f"未识别到 A 股标的 `{tokens[0]}`。示例：`/rwb sell 600519 1580`。",
            )
        sell_price: float | None = None
        if len(tokens) == 2:
            sell_price = _parse_positive_float(tokens[1])
            if sell_price is None:
                return _invalid_command(
                    raw_stripped,
                    action="sell",
                    error_code="RWB_INVALID_PRICE",
                    error_message="卖出价格必须为大于 0 的数字（或省略价格）。示例：`/rwb sell 600519 1580`。",
                )
        return ParsedCommand(
            intent="journal_sell",
            raw_text=raw_stripped,
            action="sell",
            symbol=sym,
            price=sell_price,
        )

    if canonical == "intake":
        if not body:
            return _invalid_command(
                raw_stripped,
                action="intake",
                error_code="RWB_COMMAND_MISSING_ARG",
                error_message="缺少入库内容。用法：`/rwb intake <链接或研报正文>`，或直接发送 PDF 文件。",
            )
        kind = "url" if _URL_RE.search(body) else "text"
        return ParsedCommand(
            intent="research_intake",
            raw_text=raw_stripped,
            action="intake",
            intake_kind=kind,
            content_text=body,
        )

    return _invalid_command(
        raw_stripped,
        action=action_key,
        error_code="RWB_COMMAND_UNSUPPORTED",
        error_message="指令未受支持，发送 `/rwb help` 查看可用指令。",
    )


class _ScopedLakeEnv:
    """Temporarily align `RWB_RESEARCH_LAKE_ROOT` for pure-stdlib `pit_*` helpers when overridden."""

    def __init__(self, lake_root: Path | None) -> None:
        self._lake_root = lake_root
        self._prev_pit: str | None = None
        self._prev_res: str | None = None

    def __enter__(self) -> None:
        if self._lake_root is None:
            return
        self._prev_pit = os.environ.get("RWB_PIT_LAKE_ROOT")
        self._prev_res = os.environ.get("RWB_RESEARCH_LAKE_ROOT")
        os.environ["RWB_PIT_LAKE_ROOT"] = str(self._lake_root)
        os.environ["RWB_RESEARCH_LAKE_ROOT"] = str(self._lake_root)

    def __exit__(self, *args: object) -> None:
        if self._lake_root is None:
            return
        if self._prev_pit is None:
            os.environ.pop("RWB_PIT_LAKE_ROOT", None)
        else:
            os.environ["RWB_PIT_LAKE_ROOT"] = self._prev_pit
        if self._prev_res is None:
            os.environ.pop("RWB_RESEARCH_LAKE_ROOT", None)
        else:
            os.environ["RWB_RESEARCH_LAKE_ROOT"] = self._prev_res


def _fetch_pit_insights(
    symbol: str,
    *,
    lake_root: Path,
    api_base_url: str = DEFAULT_API_BASE_URL,
    http_client: httpx.Client | None = None,
) -> tuple[dict[str, Any], str]:
    """Query local RWB 8088 `/api/research/assets/pit-insights` with pure-stdlib fallback."""
    url = f"{api_base_url.rstrip('/')}/api/research/assets/pit-insights"
    try:
        if http_client is not None:
            resp = http_client.get(url, params={"asset": symbol}, timeout=2.2)
        else:
            with httpx.Client(trust_env=False, timeout=2.2) as client:
                resp = client.get(url, params={"asset": symbol})
        if resp.status_code == 200:
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("available"):
                return payload, "http_8088"
    except (httpx.HTTPError, ValueError, OSError) as exc:
        log.warning("feishu_bot_http_8088_fallback", symbol=symbol, error=str(exc))

    with _ScopedLakeEnv(lake_root):
        return pit_diagnose_stock(symbol), "stdlib_fallback"


def format_stock_diagnosis_reply(data: dict[str, Any], *, source: str = "") -> str:
    if not data.get("available"):
        return f"当前研究湖未就绪（{data.get('reason', 'pit_lake_not_found')}）。"
    if not data.get("found"):
        return f"未查到标的 `{data.get('symbol', '--')}` 的 PIT 日线样本（{data.get('reason', 'not_found')}）。"

    sym = data.get("symbol", "")
    name = data.get("name", sym)
    as_of = data.get("as_of_date", "--")
    close = data.get("close", "--")
    headline = data.get("headline_status", "--")
    horizons = data.get("three_horizon_verdict") or {}
    metrics = data.get("key_pit_metrics") or {}
    boll = metrics.get("boll") or {}
    plan = data.get("action_and_risk_plan") or {}
    res7 = data.get("seven_dim_resonance") or {}
    veto = data.get("veto_gate") or {}
    era = data.get("wiki_era_slot") or {}

    veto_flag = "🔴 触发一票否决（强制0%仓位）" if veto.get("is_vetoed") else "🟢 通过五大排雷红线"
    veto_reasons = "；".join(str(x) for x in (veto.get("reasons") or [])[:3])
    era_label = era.get("era_id") or era.get("era_label") or "待挂载"

    lines = [
        f"【个股PIT诊断】{name} ({sym}) | {as_of} 收盘 {close}",
        f"结论：{headline}",
        f"7维共振：{res7.get('composite_score', '--')} 分（{res7.get('scored_count', 0)}/7 维有效）",
        f"排雷门：{veto_flag}" + (f" | {veto_reasons}" if veto_reasons else ""),
        f"短期(1-15日)：{horizons.get('short_term_1_15d', '--')}",
        f"中期(1-6月)：{horizons.get('medium_term_1_6m', '--')}",
        f"长期(6月-2年)：{horizons.get('long_term_6m_2y', '--')}",
        f"支撑/止损参考：MA20={metrics.get('ma20', '--')} | MA60={metrics.get('ma60', '--')} | BOLL下轨={boll.get('lower', '--')}",
        f"操作建议：{plan.get('suggested_action', '--')} | 仓位上限：{plan.get('position_cap', '--')}",
        f"Wiki Era：{era_label}" + (f" | 数据源：{source}" if source else ""),
    ]
    return "\n".join(lines)


def format_allocation_reply(alloc: dict[str, Any], fw_data: dict[str, Any]) -> str:
    if not alloc.get("available"):
        return f"当前研究湖未就绪（{alloc.get('reason', 'pit_lake_not_found')}）。"

    ms = alloc.get("market_state") or {}
    guidance = alloc.get("weekly_allocation_guidance") or {}
    agg = guidance.get("高波进攻类") or {}
    bal = guidance.get("平衡波段类") or {}
    sched = fw_data.get("meta_regime_schedule") or alloc.get("meta_regime_schedule") or {}
    active = sched.get("active_frameworks") or []
    dormant = sched.get("dormant_frameworks") or []

    def _fmt_weights(d: dict[str, Any]) -> str:
        return "、".join(f"{k}:{v}" for k, v in d.items()) if d else "--"

    lines = [
        f"【周度配置与框架状态】截至 {alloc.get('as_of_date', '--')}",
        (
            f"市场土壤：{ms.get('regime', '--')} | 趋势分 {ms.get('trend_score', '--')} | "
            f"电风扇 {ms.get('fan_rotation_speed', '--')} | 泡沫温度 {ms.get('bubble_temp_score', '--')}"
        ),
        f"风格跷跷板：{ms.get('style_seesaw', '--')} | {ms.get('fan_assessment', '')}",
        f"高波进攻档：{_fmt_weights(agg)}",
        f"平衡波段档：{_fmt_weights(bal)}",
    ]
    if active:
        lines.append("激活常胜框架：")
        for item in active[:6]:
            wt = float(item.get("suggested_weight") or 0.0) * 100.0
            lines.append(
                f"  - {item.get('name', item.get('framework_id'))} ({item.get('status', 'GREEN_ACTIVE')} {wt:.1f}%)"
            )
    else:
        lines.append("激活常胜框架：暂无（建议债金/现金防御）")
    lines.append(f"休眠框架数：{len(dormant)} 套")
    return "\n".join(lines)


def _update_stop_loss_direct(
    *,
    db_path: Path,
    lake_root: Path,
    symbol: str,
    new_stop_loss_price: float,
) -> dict[str, Any]:
    """Update `stop_loss_price` on the latest open `buy` position under `lake_write_lock`."""
    sym = normalize_canonical_symbol(symbol)
    if new_stop_loss_price <= 0:
        return {
            "updated": False,
            "reason": "stop_loss_price_must_be_positive",
            "symbol": sym,
        }
    if not db_path.is_file():
        return {"updated": False, "reason": f"lake_db_not_found:{db_path}", "symbol": sym}

    with (
        lake_write_lock(lake_root),
        connect_research(db_path=db_path, readonly=False) as conn,
    ):
        latest_row = conn.execute(
            """
            SELECT entry_id, action, trade_date, stop_loss_price
            FROM trade_decision_journal
            WHERE symbol = ? AND action IN ('buy', 'sell')
            ORDER BY trade_date DESC, created_at DESC, rowid DESC
            LIMIT 1
            """,
            (sym,),
        ).fetchone()
        if latest_row is None:
            return {"updated": False, "reason": "position_not_found", "symbol": sym}
        if str(latest_row["action"]).lower() != "buy":
            return {"updated": False, "reason": "position_already_closed", "symbol": sym}

        entry_id = str(latest_row["entry_id"])
        old_stop = latest_row["stop_loss_price"]
        conn.execute(
            "UPDATE trade_decision_journal SET stop_loss_price = ? WHERE entry_id = ?",
            (float(new_stop_loss_price), entry_id),
        )
        conn.commit()

    return {
        "updated": True,
        "entry_id": entry_id,
        "symbol": sym,
        "old_stop_loss_price": old_stop,
        "new_stop_loss_price": float(new_stop_loss_price),
    }


def _atomic_drop_hotfolder_file(
    hot_folder: Path,
    filename: str,
    content: bytes,
    *,
    require_workdisk_uuid: bool,
) -> Path:
    if require_workdisk_uuid:
        verify_workdisk_volume_uuid(hot_folder)
    hot_folder.mkdir(parents=True, exist_ok=True)
    target = hot_folder / filename
    with tempfile.NamedTemporaryFile(
        dir=hot_folder,
        prefix=f".{filename}.",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return target


@dataclass
class BotContext:
    lake_root: Path
    wiki_root: Path
    api_base_url: str = DEFAULT_API_BASE_URL
    require_workdisk_uuid: bool = True
    dry_run: bool = False
    http_client: httpx.Client | None = None

    @property
    def db_path(self) -> Path:
        return self.lake_root / "lake" / "research.sqlite3"

    @property
    def hot_folder(self) -> Path:
        return self.wiki_root / "00-intake" / "hotfolder"


def handle_owner_message(
    *,
    text: str,
    ctx: BotContext,
    attachment_name: str | None = None,
    attachment_bytes: bytes | None = None,
    event_id: str = "",
) -> dict[str, Any]:
    """Execute one already-owner-verified command and return structured result + reply text."""
    has_pdf = bool(attachment_bytes and (attachment_name or "").lower().endswith(".pdf"))
    cmd = parse_bot_command(text, db_path=ctx.db_path, has_pdf_attachment=has_pdf)

    if cmd.intent == "ignored":
        return {
            "intent": "ignored",
            "should_reply": False,
            "reply_text": "",
        }

    if cmd.intent == "invalid_command":
        return {
            "intent": "invalid_command",
            "status": "rejected",
            "action": cmd.action,
            "error_code": cmd.error_code,
            "reply_text": (
                f"【指令错误 · {cmd.error_code}】\n"
                f"{cmd.error_message}\n\n"
                "发送 `/rwb help` 查看完整指令。"
            ),
        }

    if cmd.intent == "stock_diagnose":
        data, source = _fetch_pit_insights(
            cmd.symbol,
            lake_root=ctx.lake_root,
            api_base_url=ctx.api_base_url,
            http_client=ctx.http_client,
        )
        reply = format_stock_diagnosis_reply(data, source=source)
        reply_card: dict[str, Any] | None = None
        try:
            from research_engine.ops.feishu_cards import build_stock_diagnosis_card

            reply_card = build_stock_diagnosis_card(data, source=source)
        except Exception as exc:  # noqa: BLE001
            log.warning("feishu_bot_stock_card_build_failed", symbol=cmd.symbol, error=str(exc))
        return {
            "intent": cmd.intent,
            "symbol": cmd.symbol,
            "source": source,
            "reply_text": reply,
            "reply_card": reply_card,
            "data": data,
        }

    if cmd.intent == "allocation_brief":
        with _ScopedLakeEnv(ctx.lake_root):
            alloc = pit_allocate()
            fw_data = pit_dynamic_frameworks()
        reply = format_allocation_reply(alloc, fw_data)
        reply_card = None
        if alloc.get("available") and ctx.db_path.is_file():
            try:
                from research_engine.ops.decay_monitor import generate_weekly_allocation_brief

                reply_card = generate_weekly_allocation_brief(db_path=ctx.db_path).get(
                    "feishu_card"
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("feishu_bot_brief_card_build_failed", error=str(exc))
        return {
            "intent": cmd.intent,
            "reply_text": reply,
            "reply_card": reply_card,
            "allocation": alloc,
            "frameworks": fw_data,
        }

    if cmd.intent == "journal_list":
        if not ctx.db_path.is_file():
            return {
                "intent": cmd.intent,
                "reply_text": f"当前研究湖未就绪（{ctx.db_path} 不存在）。",
                "items": [],
            }
        journal = TradeDecisionJournal(db_path=ctx.db_path, lake_root=ctx.lake_root)
        items = journal.list_decisions(limit=30)
        if not items:
            return {
                "intent": cmd.intent,
                "reply_text": "当前交易复盘账本暂无记录。可用 `/rwb buy 300308 120 --stop 108` 录入。",
                "items": [],
            }
        lines = [f"【个人持仓与决策账本】最近 {min(10, len(items))} 条："]
        for it in items[:10]:
            env = it.get("snapshot_envelope") or {}
            px = env.get("fill_price") or env.get("planned_price") or "--"
            stop = it.get("stop_loss_price")
            stop_str = f"{float(stop):.2f}" if stop is not None else "--"
            lines.append(
                f"- {it['trade_date']} {it['action'].upper()} {it['symbol']} @ {px} | 止损 {stop_str} | {it['entry_id']}"
            )
        reply_card = None
        try:
            from research_engine.ops.feishu_cards import build_journal_list_card

            reply_card = build_journal_list_card(items)
        except Exception as exc:  # noqa: BLE001
            log.warning("feishu_bot_journal_card_build_failed", error=str(exc))
        return {
            "intent": cmd.intent,
            "reply_text": "\n".join(lines),
            "reply_card": reply_card,
            "items": items,
        }

    if cmd.intent in {"journal_buy", "journal_sell"}:
        if cmd.intent == "journal_buy" and (cmd.price is None or cmd.price <= 0):
            return {
                "intent": cmd.intent,
                "status": "rejected",
                "symbol": cmd.symbol,
                "reason": "price_must_be_positive",
                "reply_text": "买入价格必须大于 0（例如：`/rwb buy 300308 120 --stop 108`）。",
            }
        if cmd.intent == "journal_sell" and cmd.price is not None and cmd.price <= 0:
            return {
                "intent": cmd.intent,
                "status": "rejected",
                "symbol": cmd.symbol,
                "reason": "price_must_be_positive",
                "reply_text": "卖出价格必须大于 0（或省略价格，例如：`/rwb sell 600519 1580`）。",
            }
        if cmd.stop_loss_price is not None and cmd.stop_loss_price <= 0:
            return {
                "intent": cmd.intent,
                "status": "rejected",
                "symbol": cmd.symbol,
                "reason": "stop_loss_price_must_be_positive",
                "reply_text": "止损价必须大于 0（例如：`/rwb buy 300308 120 --stop 108`）。",
            }
        if ctx.dry_run:
            return {
                "intent": cmd.intent,
                "dry_run": True,
                "symbol": cmd.symbol,
                "reply_text": f"[DRY-RUN] 计划记录 {cmd.intent} {cmd.symbol} price={cmd.price} stop={cmd.stop_loss_price}",
            }
        if not ctx.db_path.is_file():
            return {
                "intent": cmd.intent,
                "reply_text": f"写入失败：研究湖数据库不存在（{ctx.db_path}）。",
            }
        action = "buy" if cmd.intent == "journal_buy" else "sell"
        with _ScopedLakeEnv(ctx.lake_root):
            diag = pit_diagnose_stock(cmd.symbol)
        snap = (
            diag.get("seven_dim_resonance") if diag.get("available") and diag.get("found") else {}
        )
        era = (diag.get("wiki_era_slot") or {}).get("era_id") if isinstance(diag, dict) else None
        veto = (
            bool((diag.get("veto_gate") or {}).get("is_vetoed"))
            if isinstance(diag, dict)
            else False
        )
        rec = TradeDecisionRecord(
            symbol=cmd.symbol,
            action=action,
            trade_date=utc_today_str(),
            framework_id="feishu_personal_bot",
            stop_loss_price=cmd.stop_loss_price,
            snapshot_7d=snap if isinstance(snap, dict) else {},
            wiki_era_id=era,
            planned_price=cmd.price,
            fill_price=cmd.price,
            veto_triggered_at_entry=veto,
            notes=f"飞书个人助手录入 ({event_id or 'cli'})",
        )
        journal = TradeDecisionJournal(db_path=ctx.db_path, lake_root=ctx.lake_root)
        res = journal.record_decision(rec)
        stop_msg = f" | 止损 {cmd.stop_loss_price:.2f}" if cmd.stop_loss_price is not None else ""
        veto_warn = " ⚠️ 注意：当前标的触发排雷一票否决！" if veto else ""
        reply = (
            f"已记录 {action.upper()} {res['symbol']} @ {cmd.price if cmd.price is not None else '--'}"
            f"{stop_msg}\nentry_id: {res['entry_id']}{veto_warn}"
        )
        return {"intent": cmd.intent, "record": res, "reply_text": reply}

    if cmd.intent == "journal_update_stop":
        if cmd.stop_loss_price is None or cmd.stop_loss_price <= 0:
            return {
                "intent": cmd.intent,
                "status": "rejected",
                "symbol": cmd.symbol,
                "reason": "stop_loss_price_must_be_positive",
                "reply_text": "止损价必须大于 0（例如：`/rwb stop 600519 1450`）。",
            }
        if ctx.dry_run:
            return {
                "intent": cmd.intent,
                "dry_run": True,
                "symbol": cmd.symbol,
                "reply_text": f"[DRY-RUN] 计划改止损 {cmd.symbol} -> {cmd.stop_loss_price:.2f}",
            }
        upd = _update_stop_loss_direct(
            db_path=ctx.db_path,
            lake_root=ctx.lake_root,
            symbol=cmd.symbol,
            new_stop_loss_price=cmd.stop_loss_price,
        )
        if not upd.get("updated"):
            return {
                "intent": cmd.intent,
                "update": upd,
                "reply_text": f"改止损失败：{cmd.symbol}（{upd.get('reason', 'unknown')}）",
            }
        reply = (
            f"已更新止损位 {upd['symbol']}：{upd.get('old_stop_loss_price')} -> "
            f"{upd['new_stop_loss_price']:.2f}（entry_id: {upd['entry_id']}）"
        )
        return {"intent": cmd.intent, "update": upd, "reply_text": reply}

    if cmd.intent == "research_intake":
        if ctx.dry_run:
            return {
                "intent": cmd.intent,
                "dry_run": True,
                "intake_kind": cmd.intake_kind,
                "reply_text": f"[DRY-RUN] 计划投递 {cmd.intake_kind} 至 {ctx.hot_folder}",
            }
        ts = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
        intake_body = cmd.content_text or cmd.raw_text
        digest = hashlib.sha256(attachment_bytes or intake_body.encode("utf-8")).hexdigest()[:10]
        if cmd.intake_kind == "pdf" and attachment_bytes is not None:
            safe_name = Path(attachment_name or f"feishu_{ts}_{digest}.pdf").name
            if not safe_name.lower().endswith(".pdf"):
                safe_name = f"{safe_name}.pdf"
            dropped = _atomic_drop_hotfolder_file(
                ctx.hot_folder,
                safe_name,
                attachment_bytes,
                require_workdisk_uuid=ctx.require_workdisk_uuid,
            )
        else:
            md_body = (
                f"# 飞书投研速递 ({utc_today_str()})\n\n"
                f"- **采集时间**: `{ts}`\n"
                f"- **类型**: `{cmd.intake_kind}`\n\n"
                f"{intake_body}\n"
            ).encode()
            dropped = _atomic_drop_hotfolder_file(
                ctx.hot_folder,
                f"feishu_{ts}_{digest}.md",
                md_body,
                require_workdisk_uuid=ctx.require_workdisk_uuid,
            )

        pipeline = HotFolderIntakePipeline(
            ctx.hot_folder,
            ctx.wiki_root,
            require_workdisk_uuid=ctx.require_workdisk_uuid,
        )
        report = pipeline.scan_once()
        touched = (
            "、".join(report.touched_nodes) if report.touched_nodes else "待路由(仅入00-intake)"
        )
        reply = (
            f"已投递入库 `{dropped.name}`：扫描 {report.scanned_files} / "
            f"新入库 {report.ingested_files} / 重复跳过 {report.skipped_duplicates} / "
            f"原子 {report.total_atoms} 条 / 触达节点：{touched}"
        )
        return {
            "intent": cmd.intent,
            "intake_kind": cmd.intake_kind,
            "dropped_file": str(dropped),
            "report": {
                "scanned_files": report.scanned_files,
                "ingested_files": report.ingested_files,
                "skipped_duplicates": report.skipped_duplicates,
                "filtered_noise_files": report.filtered_noise_files,
                "failed_files": report.failed_files,
                "total_atoms": report.total_atoms,
                "touched_nodes": list(report.touched_nodes),
            },
            "reply_text": reply,
        }

    return {"intent": "help", "reply_text": RWB_HELP_TEXT}


# ---------------------------------------------------------------------------
# Feishu OpenAPI HTTP Helpers + WebSocket Event Loop
# ---------------------------------------------------------------------------


def _extract_message_text(message_obj: dict[str, Any]) -> tuple[str, str, str]:
    """Return (msg_type, text, file_key_or_name)."""
    msg_type = str(message_obj.get("message_type") or "text").strip().lower()
    raw_content = str(message_obj.get("content") or "").strip()
    parsed: dict[str, Any] = {}
    if raw_content:
        try:
            obj = json.loads(raw_content)
            if isinstance(obj, dict):
                parsed = obj
        except ValueError:
            parsed = {}

    if msg_type == "text":
        return msg_type, str(parsed.get("text") or raw_content).strip(), ""
    if msg_type == "file":
        file_key = str(parsed.get("file_key") or "").strip()
        file_name = str(parsed.get("file_name") or "feishu_attachment.pdf").strip()
        return msg_type, file_name, file_key
    if msg_type == "post":
        # Extract concatenated text elements from rich-text post
        chunks: list[str] = []
        title = str(parsed.get("title") or "").strip()
        if title:
            chunks.append(title)
        for line in parsed.get("content") or []:
            if isinstance(line, list):
                for elem in line:
                    if isinstance(elem, dict) and elem.get("text"):
                        chunks.append(str(elem["text"]))
        return msg_type, " ".join(chunks).strip(), ""
    return msg_type, str(parsed.get("text") or raw_content).strip(), ""


class FeishuOpenApiClient:
    """Minimal async Feishu HTTP client (token cache + reply + file download)."""

    def __init__(
        self,
        config: FeishuBotConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        api_base_url: str = FEISHU_API_BASE_URL,
        token_url: str = FEISHU_TOKEN_URL,
        ws_endpoint_url: str = FEISHU_WS_ENDPOINT_URL,
    ) -> None:
        self._config = config
        self._transport = transport
        self._api_base_url = api_base_url.rstrip("/")
        self._token_url = token_url
        self._ws_endpoint_url = ws_endpoint_url
        self._cached_token: str = ""
        self._token_expires_at: float = 0.0

    async def fetch_ws_endpoint(self) -> dict[str, Any]:
        async with httpx.AsyncClient(
            transport=self._transport,
            trust_env=False,
            timeout=10.0,
        ) as client:
            resp = await client.post(
                self._ws_endpoint_url,
                headers={"locale": "zh"},
                json={
                    "AppID": self._config.app_id,
                    "AppSecret": self._config.app_secret,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
        if int(payload.get("code", -1)) != 0:
            raise RuntimeError(f"feishu_ws_endpoint_error:code={payload.get('code')}")
        data = payload.get("data") or {}
        ws_url = str(data.get("URL") or "").strip()
        if not ws_url:
            raise RuntimeError("feishu_ws_endpoint_missing_url")
        return data

    async def get_tenant_access_token(self) -> str:
        now = time.monotonic()
        if self._cached_token and now < self._token_expires_at - 60.0:
            return self._cached_token
        async with httpx.AsyncClient(
            transport=self._transport,
            trust_env=False,
            timeout=10.0,
        ) as client:
            resp = await client.post(
                self._token_url,
                json={
                    "app_id": self._config.app_id,
                    "app_secret": self._config.app_secret,
                },
            )
            resp.raise_for_status()
            payload = resp.json()
        if int(payload.get("code", -1)) != 0:
            raise RuntimeError(f"feishu_tenant_token_error:code={payload.get('code')}")
        token = str(payload.get("tenant_access_token") or "").strip()
        expire = int(payload.get("expire") or 7200)
        if not token:
            raise RuntimeError("feishu_tenant_token_empty")
        self._cached_token = token
        self._token_expires_at = now + max(120, expire)
        return token

    async def reply_text(
        self,
        *,
        text: str,
        reply_to_message_id: str | None = None,
    ) -> dict[str, Any]:
        token = await self.get_tenant_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        content_json = json.dumps({"text": text[:3800]}, ensure_ascii=False)
        async with httpx.AsyncClient(
            transport=self._transport,
            trust_env=False,
            timeout=10.0,
        ) as client:
            if reply_to_message_id:
                resp = await client.post(
                    f"{self._api_base_url}/im/v1/messages/{reply_to_message_id}/reply",
                    headers=headers,
                    json={"msg_type": "text", "content": content_json},
                )
            else:
                resp = await client.post(
                    f"{self._api_base_url}/im/v1/messages",
                    params={"receive_id_type": self._config.receive_id_type},
                    headers=headers,
                    json={
                        "receive_id": self._config.receive_id,
                        "msg_type": "text",
                        "content": content_json,
                    },
                )
            resp.raise_for_status()
            return resp.json()

    async def reply_card(
        self,
        *,
        card: dict[str, Any],
        reply_to_message_id: str | None = None,
        fallback_text: str = "",
    ) -> dict[str, Any]:
        """Send a Feishu Interactive Card JSON 2.0 payload with automatic text fallback."""
        try:
            token = await self.get_tenant_access_token()
            headers = {"Authorization": f"Bearer {token}"}
            content_json = json.dumps(card, ensure_ascii=False)
            async with httpx.AsyncClient(
                transport=self._transport,
                trust_env=False,
                timeout=10.0,
            ) as client:
                if reply_to_message_id:
                    resp = await client.post(
                        f"{self._api_base_url}/im/v1/messages/{reply_to_message_id}/reply",
                        headers=headers,
                        json={"msg_type": "interactive", "content": content_json},
                    )
                else:
                    resp = await client.post(
                        f"{self._api_base_url}/im/v1/messages",
                        params={"receive_id_type": self._config.receive_id_type},
                        headers=headers,
                        json={
                            "receive_id": self._config.receive_id,
                            "msg_type": "interactive",
                            "content": content_json,
                        },
                    )
                resp.raise_for_status()
                payload = resp.json()
                if int(payload.get("code", -1)) == 0:
                    return payload
                log.warning("feishu_bot_card_send_nonzero", code=payload.get("code"))
        except Exception as exc:  # noqa: BLE001
            log.warning("feishu_bot_card_send_failed", error=str(exc))
        if fallback_text:
            return await self.reply_text(
                text=fallback_text,
                reply_to_message_id=reply_to_message_id,
            )
        return {"code": -1}

    async def download_message_file(self, *, message_id: str, file_key: str) -> bytes:
        token = await self.get_tenant_access_token()
        async with httpx.AsyncClient(
            transport=self._transport,
            trust_env=False,
            timeout=30.0,
        ) as client:
            resp = await client.get(
                f"{self._api_base_url}/im/v1/messages/{message_id}/resources/{file_key}",
                params={"type": "file"},
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            return resp.content


class FeishuPersonalWsBot:
    """Async Feishu WebSocket client processing owner-only `im.message.receive_v1` events."""

    def __init__(
        self,
        config: FeishuBotConfig,
        ctx: BotContext,
        *,
        api_client: FeishuOpenApiClient | None = None,
    ) -> None:
        self.config = config
        self.ctx = ctx
        self.api_client = api_client or FeishuOpenApiClient(config)
        self._dedup = BoundedIdCache(max_size=2048)
        self._fragments: dict[str, tuple[int, dict[int, bytes]]] = {}

    def _assemble_payload(self, frame: Pbbp2Frame) -> bytes | None:
        msg_id = frame.get_header("message_id")
        try:
            total = int(frame.get_header("sum", "1") or "1")
            seq = int(frame.get_header("seq", "0") or "0")
        except ValueError:
            log.warning("feishu_bot_malformed_fragment_header", message_id=msg_id)
            return None

        if total < 1 or total > 64 or seq < 0 or seq >= total:
            log.warning(
                "feishu_bot_out_of_range_fragment_header",
                message_id=msg_id,
                total=total,
                seq=seq,
            )
            return None

        if total == 1:
            return frame.payload

        if not msg_id:
            log.warning("feishu_bot_fragment_missing_message_id", total=total, seq=seq)
            return None

        if msg_id not in self._fragments:
            # Bound fragment buffer size
            if len(self._fragments) >= 128:
                oldest_key = next(iter(self._fragments))
                self._fragments.pop(oldest_key, None)
            self._fragments[msg_id] = (total, {})

        expected_total, parts = self._fragments[msg_id]
        if expected_total != total:
            log.warning(
                "feishu_bot_fragment_total_mismatch",
                message_id=msg_id,
                expected=expected_total,
                got=total,
            )
            self._fragments.pop(msg_id, None)
            return None

        parts[seq] = frame.payload
        if len(parts) < expected_total or not all(i in parts for i in range(expected_total)):
            return None
        self._fragments.pop(msg_id, None)
        return b"".join(parts[i] for i in range(expected_total))

    async def process_event_payload(
        self,
        event_payload: dict[str, Any],
        *,
        send_reply: bool = True,
    ) -> dict[str, Any]:
        header = (
            event_payload.get("header") if isinstance(event_payload.get("header"), dict) else {}
        )
        event_type = str(header.get("event_type") or event_payload.get("event_type") or "")
        event = event_payload.get("event") if isinstance(event_payload.get("event"), dict) else {}
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        event_id = str(header.get("event_id") or "")
        message_id = str(message.get("message_id") or "")

        if not is_authorized_owner(event_payload, self.config.bound_open_id):
            log.warning("feishu_bot_rejected_unauthorized_sender", event_type=event_type)
            return {"status": "rejected_unauthorized_sender", "handled": False}

        dedup_key = event_id or message_id
        if dedup_key and self._dedup.seen_or_add(dedup_key):
            return {"status": "skipped_duplicate", "handled": False, "dedup_key": dedup_key}

        if event_type == "card.action.trigger":
            action_obj = event.get("action") if isinstance(event.get("action"), dict) else {}
            val = action_obj.get("value") if isinstance(action_obj.get("value"), dict) else {}
            rwb_act = str(val.get("rwb_action") or "").strip().lower()
            tier = str(val.get("tier") or "").strip().lower()

            if rwb_act == "refresh_brief" and tier in {
                "pre_market",
                "midday",
                "daily_post_close",
                "weekly",
                "weekly_allocation",
            }:
                result = await asyncio.to_thread(self._generate_tier_brief_card, tier)
            else:
                cmd_text = ""
                if rwb_act == "stock" and val.get("symbol"):
                    cmd_text = f"/rwb stock {str(val['symbol']).strip()}"
                elif rwb_act == "positions":
                    cmd_text = "/rwb positions"
                elif rwb_act == "refresh_brief":
                    cmd_text = "/rwb brief"
                else:
                    return {"status": "ignored_card_action", "handled": False, "action": rwb_act}

                result = await asyncio.to_thread(
                    handle_owner_message,
                    text=cmd_text,
                    ctx=self.ctx,
                    event_id=event_id,
                )
            if send_reply and not self.ctx.dry_run:
                reply_text = str(result.get("reply_text") or "").strip()
                reply_card = result.get("reply_card")
                if isinstance(reply_card, dict) and hasattr(self.api_client, "reply_card"):
                    await self.api_client.reply_card(
                        card=reply_card,
                        reply_to_message_id=None,
                        fallback_text=reply_text,
                    )
                elif reply_text:
                    await self.api_client.reply_text(text=reply_text, reply_to_message_id=None)
            return {"status": "ok", "handled": True, "card_action": rwb_act, **result}

        if event_type and event_type != "im.message.receive_v1":
            return {"status": "ignored_event_type", "handled": False, "event_type": event_type}

        chat_type = str(message.get("chat_type") or "").strip().lower()
        if chat_type != "p2p":
            log.warning(
                "feishu_bot_rejected_non_p2p",
                chat_type=chat_type or "missing",
                event_id=event_id,
            )
            return {
                "status": "rejected_non_p2p",
                "handled": False,
                "chat_type": chat_type or "missing",
            }

        msg_type, text, file_key = _extract_message_text(message)
        if msg_type not in {"text", "post", "file"}:
            return {
                "status": "ignored_message_type",
                "handled": False,
                "message_type": msg_type,
            }

        attachment_bytes: bytes | None = None
        attachment_name: str | None = None
        if msg_type == "file":
            if not (file_key and message_id and text.lower().endswith(".pdf")):
                return {
                    "status": "ignored_non_pdf_file",
                    "handled": False,
                    "file_name": text,
                }
            attachment_name = text
            attachment_bytes = await self.api_client.download_message_file(
                message_id=message_id,
                file_key=file_key,
            )

        result = await asyncio.to_thread(
            handle_owner_message,
            text=text,
            ctx=self.ctx,
            attachment_name=attachment_name,
            attachment_bytes=attachment_bytes,
            event_id=event_id,
        )
        if result.get("intent") == "ignored" or result.get("should_reply") is False:
            return {"status": "ignored_non_rwb", "handled": False, **result}

        if send_reply and not self.ctx.dry_run:
            reply_text = str(result.get("reply_text") or "").strip()
            reply_card = result.get("reply_card")
            if isinstance(reply_card, dict) and hasattr(self.api_client, "reply_card"):
                await self.api_client.reply_card(
                    card=reply_card,
                    reply_to_message_id=message_id or None,
                    fallback_text=reply_text,
                )
            elif reply_text:
                await self.api_client.reply_text(
                    text=reply_text,
                    reply_to_message_id=message_id or None,
                )
        return {"status": "ok", "handled": True, **result}

    def _generate_tier_brief_card(self, tier: str) -> dict[str, Any]:
        """Generate a fresh brief card matching the clicked card's tier."""
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                if tier == "pre_market":
                    from research_engine.ops.market_briefs import generate_pre_market_brief

                    res = generate_pre_market_brief(db_path=self.ctx.db_path, output_dir=tmp)
                elif tier == "midday":
                    from research_engine.ops.market_briefs import generate_midday_brief

                    res = generate_midday_brief(db_path=self.ctx.db_path, output_dir=tmp)
                elif tier == "daily_post_close":
                    from research_engine.ops.market_briefs import generate_daily_post_close_brief

                    res = generate_daily_post_close_brief(db_path=self.ctx.db_path, output_dir=tmp)
                else:
                    from research_engine.ops.decay_monitor import generate_weekly_allocation_brief

                    res = generate_weekly_allocation_brief(db_path=self.ctx.db_path, output_dir=tmp)
                card = res.get("feishu_card")
                if isinstance(card, dict):
                    return {
                        "intent": "brief",
                        "tier": tier,
                        "reply_card": card,
                        "reply_text": f"已刷新 {tier} 最新投研简报。",
                    }
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            log.warning("feishu_bot_refresh_brief_failed", tier=tier, error=str(exc))
        return handle_owner_message(text="/rwb brief", ctx=self.ctx, event_id="")

    async def handle_ws_frame(self, raw_bytes: bytes, ws: Any) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            frame = Pbbp2Frame.decode(raw_bytes)
        except (ValueError, UnicodeDecodeError) as exc:
            log.warning("feishu_bot_invalid_pbbp2_frame", error=str(exc))
            return {"method": -1, "status": "invalid_frame"}
        frame_type = frame.get_header("type")
        if frame.method == 0:
            # Control frame (ping/pong)
            return {"method": 0, "type": frame_type}

        if frame.method == 1 and frame_type in {"event", "card"}:
            assembled = self._assemble_payload(frame)
            if assembled is None:
                return {"method": 1, "status": "buffered_or_ignored_fragment"}

            payload: dict[str, Any] | None = None
            try:
                parsed = json.loads(assembled.decode("utf-8"))
                if isinstance(parsed, dict):
                    payload = parsed
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                log.warning("feishu_bot_invalid_event_json", error=str(exc))

            header = (
                payload.get("header")
                if isinstance(payload, dict) and isinstance(payload.get("header"), dict)
                else {}
            )
            event_type = str(
                header.get("event_type")
                or (payload.get("event_type") if isinstance(payload, dict) else "")
                or ""
            )
            is_card_callback = frame_type == "card" or event_type == "card.action.trigger"

            ack_data: dict[str, Any] | None = None
            if is_card_callback:
                if payload is not None and is_authorized_owner(payload, self.config.bound_open_id):
                    ack_data = {
                        "toast": {"type": "info", "content": "已收到指令，正在推送最新卡片..."}
                    }
                else:
                    ack_data = {"toast": {"type": "error", "content": "仅限绑定本人操作"}}

            ack = build_ack_frame(
                frame,
                code=200,
                biz_rt_ms=int((time.monotonic() - t0) * 1000),
                data=ack_data,
            )
            await ws.send(ack.encode())

            if payload is None:
                return {"method": 1, "status": "invalid_json"}

            return await self.process_event_payload(payload, send_reply=True)

        return {"method": frame.method, "type": frame_type}

    async def _ping_loop(
        self,
        *,
        ws: Any,
        stop_ping: asyncio.Event,
        ping_interval: int,
        service_id: int,
    ) -> None:
        seq = 1
        while not stop_ping.is_set():
            await asyncio.sleep(ping_interval)
            if stop_ping.is_set():
                break
            await ws.send(build_ping_frame(service_id=service_id, seq_id=seq).encode())
            seq += 1

    async def run_forever(self, *, max_reconnects: int | None = None) -> None:
        attempt = 0
        while max_reconnects is None or attempt <= max_reconnects:
            try:
                ws_info = await self.api_client.fetch_ws_endpoint()
                ws_url = str(ws_info["URL"])
                client_cfg = ws_info.get("ClientConfig") or {}
                ping_interval = max(15, int(client_cfg.get("PingInterval") or 120))
                service_id = 0
                qs = urlparse(ws_url).query
                for part in qs.split("&"):
                    if part.startswith("service_id="):
                        try:
                            service_id = int(part.split("=", 1)[1])
                        except ValueError:
                            service_id = 0

                async with websockets.connect(ws_url) as ws:
                    attempt = 0
                    stop_ping = asyncio.Event()
                    ping_task = asyncio.create_task(
                        self._ping_loop(
                            ws=ws,
                            stop_ping=stop_ping,
                            ping_interval=ping_interval,
                            service_id=service_id,
                        )
                    )
                    try:
                        async for raw in ws:
                            if isinstance(raw, bytes):
                                await self.handle_ws_frame(raw, ws)
                    finally:
                        stop_ping.set()
                        ping_task.cancel()
                        try:
                            await ping_task
                        except asyncio.CancelledError:
                            pass
            except (
                OSError,
                RuntimeError,
                ValueError,
                websockets.WebSocketException,
                httpx.HTTPError,
            ) as exc:
                attempt += 1
                backoff = min(60.0, 2.0 ** min(attempt, 6))
                log.warning(
                    "feishu_ws_reconnecting", attempt=attempt, backoff_s=backoff, error=str(exc)
                )
                await asyncio.sleep(backoff)


# ---------------------------------------------------------------------------
# Self-Check & CLI Entrypoint
# ---------------------------------------------------------------------------


def run_self_check(
    *,
    config_path: Path | str | None = None,
    lake_root: Path | None = None,
    wiki_root: Path | None = None,
) -> dict[str, Any]:
    resolved_lake = lake_root or resolve_research_lake_root()
    resolved_wiki = wiki_root or DEFAULT_WIKI_ROOT
    cfg_status: dict[str, Any]
    try:
        cfg = load_feishu_config(config_path, require_0600=True)
        cfg_status = {"ok": True, **cfg.redacted_summary()}
    except (OSError, ValueError, TypeError, PermissionError) as exc:
        cfg_status = {
            "ok": False,
            "config_path": str(resolve_feishu_config_path(config_path)),
            "error": str(exc),
        }

    return {
        "status": "PASS" if cfg_status["ok"] else "FAIL",
        "websockets_version": getattr(websockets, "__version__", "unknown"),
        "httpx_version": getattr(httpx, "__version__", "unknown"),
        "config": cfg_status,
        "lake_root": str(resolved_lake),
        "lake_db_exists": (resolved_lake / "lake" / "research.sqlite3").is_file(),
        "wiki_root": str(resolved_wiki),
        "wiki_hotfolder_exists": (resolved_wiki / "00-intake" / "hotfolder").is_dir(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", default=False)
    parser.add_argument("--self-check", action="store_true", default=False)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--lake-root", type=Path, default=None)
    parser.add_argument("--wiki-root", type=Path, default=None)
    parser.add_argument("--api-base-url", type=str, default=DEFAULT_API_BASE_URL)
    parser.add_argument(
        "--message", type=str, default=None, help="Simulate one owner message in dry-run"
    )
    args = parser.parse_args(argv)

    lake_root = args.lake_root or resolve_research_lake_root()
    wiki_root = args.wiki_root or DEFAULT_WIKI_ROOT

    if args.self_check:
        res = run_self_check(config_path=args.config, lake_root=lake_root, wiki_root=wiki_root)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["status"] == "PASS" else 1

    cfg = load_feishu_config(args.config, require_0600=True)
    ctx = BotContext(
        lake_root=lake_root,
        wiki_root=wiki_root,
        api_base_url=args.api_base_url,
        require_workdisk_uuid=str(wiki_root).startswith("/Volumes/WorkDisk"),
        dry_run=bool(args.dry_run),
    )

    if args.dry_run:
        summary: dict[str, Any] = {
            "status": "DRY_RUN_READY",
            "config": cfg.redacted_summary(),
            "lake_root": str(lake_root),
            "wiki_root": str(wiki_root),
            "api_base_url": args.api_base_url,
        }
        if args.message:
            summary["simulated_dispatch"] = handle_owner_message(text=args.message, ctx=ctx)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    bot = FeishuPersonalWsBot(cfg, ctx)
    asyncio.run(bot.run_forever())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
