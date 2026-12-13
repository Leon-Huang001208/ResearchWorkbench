"""Multi-entry automated intake pipeline for research-wiki V2 (Hot Folder + WeChat/Feishu adapters).

Architecture (V2-3.4):
1. HotFolderIntakePipeline: scans a local drop folder for PDFs, meeting minutes,
   plain text/Markdown notes, and legal WeChat/Feishu JSON exports.
2. Deduplicates deterministically by file SHA-256 + atom_id ledger (`hotfolder-state.json`).
3. Routes every accepted atom through `00-intake/` -> noise filter -> `route_atom_to_leaf_nodes`
   -> strict 1-Hop `apply_one_hop_update` (logging to `00-intake/dispatch-log.md`) -> index sync.
4. WeChatExportAdapter & FeishuBotIntakeAdapter: read-only, zero-credential-hardcoding
   ingestion contracts; live external bot credentials remain explicitly `MANUAL_REQUIRED`.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..llm_wiki.graph_schema import (
    AtomicIntelCard,
    SourceTierV2,
    compute_atom_id,
    utc_now_iso,
    utc_today_str,
)
from ..llm_wiki.graph_vault import (
    apply_one_hop_update,
    submit_intake_atom,
    verify_workdisk_volume_uuid,
)
from ..llm_wiki.wiki_index import rebuild_wiki_index
from .kb_classify import classify_research_text, infer_change_route, route_atom_to_leaf_nodes
from .meeting_minutes_intake import ingest_meeting_minutes_to_intake
from .mineru_pdf_intake import (
    compute_file_sha256,
    extract_pdf_local,
    write_pdf_provenance_card,
)

log = get_logger(__name__)

SUPPORTED_HOTFOLDER_EXTENSIONS = frozenset({".pdf", ".md", ".markdown", ".txt", ".json"})

_NOISE_PATTERNS = (
    re.compile(r"^\[(?:表情|图片|语音|视频|撤回了一条消息|红包|转账)\]$"),
    re.compile(r"^(?:收到|好的|谢谢|感谢|辛苦了|明白|OK|ok|1|666)[!！。.\s]*$"),
    re.compile(r"^(?:免责声明|风险提示：本群仅作交流)"),
)

_MEETING_HINT_RE = re.compile(
    r"(?:电话会|纪要|Q\s*[:：]|A\s*[:：]|主持人|发言人|管理层|调研纪要|\[\d{2}:\d{2}:\d{2}\])"
)


@dataclass(frozen=True)
class IntakeFileReceipt:
    source_path: str
    file_sha256: str
    entry_kind: str
    status: str  # "ingested" | "skipped_duplicate" | "filtered_noise" | "failed"
    atoms_submitted: int = 0
    touched_nodes: tuple[str, ...] = ()
    source_tier: str = ""
    error: str = ""


@dataclass(frozen=True)
class IntakeBatchReport:
    scanned_files: int
    ingested_files: int
    skipped_duplicates: int
    filtered_noise_files: int
    failed_files: int
    total_atoms: int
    touched_nodes: tuple[str, ...]
    index_rebuilt: bool
    receipts: list[IntakeFileReceipt] = field(default_factory=list)


def is_noise_text(text: str, *, min_chars: int = 12) -> bool:
    """Deterministic L0 noise filter for chat chatter and empty fragments."""
    cleaned = " ".join(str(text or "").split()).strip()
    if len(cleaned) < min_chars:
        return True
    return any(pat.match(cleaned) for pat in _NOISE_PATTERNS)


def _split_text_into_claims(text: str, *, max_claims: int = 5) -> list[str]:
    """Split a plain note/article into concise atomic claims while filtering boilerplate."""
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    claims: list[str] = []
    for para in paragraphs:
        compact = " ".join(para.splitlines()).strip()
        if compact.startswith("#") or is_noise_text(compact, min_chars=16):
            continue
        claims.append(compact[:320])
        if len(claims) >= max_claims:
            break
    if not claims:
        compact_all = " ".join(text.splitlines()).strip()
        if not is_noise_text(compact_all, min_chars=12):
            claims.append(compact_all[:320])
    return claims


class WeChatExportAdapter:
    """Read-only parser for legally exported WeChat / WeFlow JSON or TXT chat records.

    Never connects to private WeChat memory or unofficial hooks. All extracted claims
    are strictly tagged `source_tier="social"` (`allows_exact_numbers=False`).
    """

    @staticmethod
    def looks_like_wechat_export(payload: Any) -> bool:
        if isinstance(payload, dict):
            if str(payload.get("channel") or payload.get("platform") or "").lower() in {
                "wechat",
                "weixin",
                "weflow",
            }:
                return True
            if isinstance(payload.get("messages"), list) and (
                "chatroom" in payload or "talker" in payload or "wechat_export" in payload
            ):
                return True
        return False

    @classmethod
    def parse_export(
        cls,
        payload: dict[str, Any],
        *,
        source_id: str = "wechat_export",
        max_atoms: int = 10,
    ) -> list[AtomicIntelCard]:
        """Convert legally exported WeChat JSON messages into denoised social AtomicIntelCards."""
        messages = payload.get("messages")
        if not isinstance(messages, list):
            return []
        room_name = str(payload.get("chatroom") or payload.get("talker") or "微信导出")
        cards: list[AtomicIntelCard] = []
        seen_ids: set[str] = set()
        for idx, msg in enumerate(messages):
            if not isinstance(msg, dict):
                continue
            content = str(msg.get("content") or msg.get("text") or "").strip()
            if is_noise_text(content, min_chars=14):
                continue
            sender = str(msg.get("sender") or msg.get("author") or "群成员").strip()
            msg_date = str(msg.get("date") or msg.get("timestamp") or utc_today_str())[:10]
            classified = classify_research_text(f"{room_name} {content}")
            sw1 = classified.industries[0] if classified.industries else ""
            route = infer_change_route(content)
            claim = f"[{room_name}/{sender}] {content[:260]}"
            atom_id = compute_atom_id(
                source_id=f"{source_id}:{idx}",
                claim=claim,
                event_date=msg_date,
                target_hint=sw1 or room_name,
            )
            if atom_id in seen_ids:
                continue
            seen_ids.add(atom_id)
            cards.append(
                AtomicIntelCard(
                    source_id=source_id,
                    source_tier="social",
                    claim=claim,
                    event_date=msg_date,
                    title=f"微信导出线索：{room_name}",
                    evidence="合法导出记录（social 非正式信源，仅提取机制与情绪线索，禁止引用作财务定数）",
                    sw1=sw1,
                    themes=(classified.category,) if classified.category else (),
                    entities=tuple(classified.detected_codes[:5]),
                    suggested_route=route,
                    atom_id=atom_id,
                )
            )
            if len(cards) >= max_atoms:
                break
        log.info("intake_wechat_export_parsed", room=room_name, cards=len(cards))
        return cards


class FeishuBotIntakeAdapter:
    """Read-only Feishu Bot event / exported file payload adapter contract.

    Live webhook registration, AppID, Verification Token, and Encrypt Key are never
    hardcoded and remain explicitly `MANUAL_REQUIRED` until configured by the user.
    """

    @staticmethod
    def looks_like_feishu_payload(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        if str(payload.get("channel") or payload.get("platform") or "").lower() in {
            "feishu",
            "lark",
        }:
            return True
        header = payload.get("header")
        return isinstance(header, dict) and str(header.get("event_type") or "").startswith("im.")

    @staticmethod
    def verify_token(payload: dict[str, Any], expected_token: str | None) -> bool:
        """Constant-time verification token check; fails closed when expected_token is empty string."""
        if expected_token is None:
            return True
        if not expected_token:
            return False
        header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
        provided = str(header.get("token") or payload.get("token") or "")
        return bool(provided) and hmac.compare_digest(provided, expected_token)

    @classmethod
    def parse_payload(
        cls,
        payload: dict[str, Any],
        *,
        expected_verification_token: str | None = None,
        source_tier: SourceTierV2 = "meeting_note",
    ) -> list[AtomicIntelCard]:
        """Parse a Feishu Bot event or exported JSON payload into AtomicIntelCards."""
        if not cls.verify_token(payload, expected_verification_token):
            raise PermissionError("feishu_verification_token_mismatch")

        header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
        event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
        event_id = str(header.get("event_id") or payload.get("event_id") or "feishu_event")
        raw_items: list[dict[str, Any]] = []

        if isinstance(payload.get("items"), list):
            raw_items = [item for item in payload["items"] if isinstance(item, dict)]
        elif isinstance(event.get("message"), dict):
            msg = event["message"]
            raw_content = msg.get("content") or ""
            text = ""
            if isinstance(raw_content, str):
                try:
                    parsed = json.loads(raw_content)
                    text = (
                        str(parsed.get("text") or raw_content)
                        if isinstance(parsed, dict)
                        else raw_content
                    )
                except ValueError:
                    text = raw_content
            raw_items = [
                {
                    "title": str(payload.get("title") or "飞书投研转发"),
                    "text": text,
                    "date": str(payload.get("date") or utc_today_str())[:10],
                }
            ]
        elif payload.get("text") or payload.get("content"):
            raw_items = [
                {
                    "title": str(payload.get("title") or "飞书投研导入"),
                    "text": str(payload.get("text") or payload.get("content")),
                    "date": str(payload.get("date") or utc_today_str())[:10],
                }
            ]

        cards: list[AtomicIntelCard] = []
        for idx, item in enumerate(raw_items):
            text = str(item.get("text") or item.get("content") or "").strip()
            if is_noise_text(text, min_chars=12):
                continue
            title = str(item.get("title") or "飞书投研导入").strip()
            ev_date = str(item.get("date") or utc_today_str())[:10]
            classified = classify_research_text(f"{title}\n{text}")
            sw1 = classified.industries[0] if classified.industries else ""
            route = infer_change_route(text)
            atom_id = compute_atom_id(
                source_id=f"feishu:{event_id}:{idx}",
                claim=text[:280],
                event_date=ev_date,
                target_hint=sw1 or title,
            )
            cards.append(
                AtomicIntelCard(
                    source_id=f"feishu:{event_id}",
                    source_tier=source_tier,
                    claim=text[:280],
                    event_date=ev_date,
                    title=title,
                    evidence="飞书 Bot 只读导入（严禁写入凭据，遵循信源分级）",
                    sw1=sw1,
                    themes=(classified.category,) if classified.category else (),
                    entities=tuple(classified.detected_codes[:5]),
                    suggested_route=route,
                    atom_id=atom_id,
                )
            )
        log.info("intake_feishu_payload_parsed", event_id=event_id, cards=len(cards))
        return cards


def bot_integration_readiness(
    *,
    hot_folder: Path | None = None,
    feishu_app_configured: bool = False,
    wechat_export_dir_configured: bool = False,
) -> dict[str, Any]:
    """Report honest readiness for all V2-3.4 intake channels without faking external bots."""
    return {
        "hot_folder": {
            "status": (
                "READY" if (hot_folder is not None and hot_folder.is_dir()) else "CONFIGURABLE"
            ),
            "path": str(hot_folder) if hot_folder is not None else "",
            "supported_extensions": sorted(SUPPORTED_HOTFOLDER_EXTENSIONS),
        },
        "wechat_export_adapter": {
            "status": (
                "READY_READONLY_CONTRACT" if wechat_export_dir_configured else "MANUAL_REQUIRED"
            ),
            "source_tier": "social",
            "manual_steps": [
                "由用户指定合法导出的微信/WeFlow JSON 或 TXT 目录（不挂钩私有客户端进程）",
            ],
        },
        "feishu_bot_adapter": {
            "status": "READY_READONLY_CONTRACT" if feishu_app_configured else "MANUAL_REQUIRED",
            "source_tier": "meeting_note",
            "manual_steps": [
                "在 RWB 本机设置页/系统凭据库配置飞书 AppID、Verification Token 与订阅事件入口（严禁明文入库）",
            ],
        },
    }


class HotFolderIntakePipeline:
    """Deterministic local hot-folder batch/poll intake pipeline feeding research-wiki V2."""

    def __init__(
        self,
        hot_folder: Path | str,
        wiki_root: Path | str,
        *,
        state_path: Path | str | None = None,
        auto_rebuild_index: bool = True,
        require_workdisk_uuid: bool = True,
    ) -> None:
        self.hot_folder = Path(hot_folder)
        self.wiki_root = Path(wiki_root)
        self.state_path = (
            Path(state_path)
            if state_path is not None
            else self.wiki_root / "00-intake" / "hotfolder-state.json"
        )
        self.auto_rebuild_index = auto_rebuild_index
        self.require_workdisk_uuid = require_workdisk_uuid

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.is_file():
            return {"processed_sha256": {}, "updated_at": ""}
        try:
            loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("processed_sha256"), dict):
                return loaded
        except (OSError, ValueError):
            pass
        return {"processed_sha256": {}, "updated_at": ""}

    def _save_state(self, state: dict[str, Any]) -> None:
        state["updated_at"] = utc_now_iso()
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=self.state_path.parent,
            prefix=f".{self.state_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp.write(json.dumps(state, ensure_ascii=False, indent=2))
            tmp_name = tmp.name
        os.replace(tmp_name, self.state_path)

    def _available_wiki_nodes(self) -> set[str]:
        index_db = self.wiki_root / "wiki_index.sqlite"
        if index_db.is_file():
            try:
                with sqlite3.connect(f"file:{index_db}?mode=ro", uri=True) as conn:
                    rows = conn.execute("SELECT node_id FROM nodes").fetchall()
                    if rows:
                        return {str(r[0]) for r in rows if r[0]}
            except sqlite3.Error:
                pass
        from ..llm_wiki.graph_schema import split_frontmatter

        nodes: set[str] = set()
        for domain in (
            "01-macro",
            "02-strategy",
            "03-industries",
            "04-themes",
            "05-companies",
            "06-methodology",
        ):
            dom_dir = self.wiki_root / domain
            if dom_dir.is_dir():
                for md in dom_dir.rglob("*.md"):
                    try:
                        meta, _ = split_frontmatter(md.read_text(encoding="utf-8"))
                        nid = str(meta.get("id") or md.stem).strip()
                    except OSError:
                        nid = md.stem
                    if nid:
                        nodes.add(nid)
        return nodes

    def _route_and_apply_cards(self, cards: list[AtomicIntelCard]) -> tuple[int, list[str]]:
        touched: list[str] = []
        submitted = 0
        available_nodes = self._available_wiki_nodes()
        for card in cards:
            submit_intake_atom(self.wiki_root, card)
            submitted += 1
            route_text = f"{card.title}\n{card.sw1}\n{' '.join(card.entities)}\n{card.claim}"
            decision = route_atom_to_leaf_nodes(
                route_text,
                available_nodes=available_nodes or None,
                max_targets=2,
            )
            valid_targets = [nid for nid in decision.target_node_ids if nid in available_nodes]
            if not valid_targets:
                continue
            res = apply_one_hop_update(
                self.wiki_root,
                card,
                valid_targets,
                route=card.suggested_route or decision.change_route,
                hop_depth=0,
                max_targets=2,
                rebuild_index=False,
            )
            for nid in res.touched_nodes:
                if nid not in touched:
                    touched.append(nid)
        return submitted, touched

    def _process_single_file(self, file_path: Path, file_sha: str) -> IntakeFileReceipt:
        suffix = file_path.suffix.lower()
        try:
            if suffix == ".pdf":
                derived_dir = self.wiki_root / "00-intake" / "derived" / file_sha[:16]
                extraction = extract_pdf_local(
                    file_path,
                    derived_dir=derived_dir,
                    engine="auto_l0",
                )
                if extraction.status == "failed":
                    return IntakeFileReceipt(
                        source_path=str(file_path),
                        file_sha256=file_sha,
                        entry_kind="pdf_report",
                        status="failed",
                        source_tier="broker_report",
                        error=extraction.error or "pdf_extraction_failed",
                    )
                write_pdf_provenance_card(
                    self.wiki_root,
                    extraction,
                )
                md_excerpt = ""
                if extraction.markdown_path and Path(extraction.markdown_path).is_file():
                    md_excerpt = Path(extraction.markdown_path).read_text(
                        encoding="utf-8", errors="replace"
                    )[:2000]
                claim = (
                    f"新入库研报《{extraction.title}》"
                    f"（{extraction.broker or '未知机构'}，{extraction.page_count} 页，分级 {extraction.value_tier}）"
                )
                file_date = datetime.fromtimestamp(file_path.stat().st_mtime, tz=UTC).strftime(
                    "%Y-%m-%d"
                )
                card = AtomicIntelCard(
                    source_id=extraction.doc_id,
                    source_tier="broker_report",
                    claim=claim,
                    event_date=extraction.publish_date or file_date,
                    title=extraction.title,
                    evidence=f"只读原件：{file_path.name}（零拷贝，SHA-256={file_sha[:12]}）",
                    sw1=extraction.sw1,
                    entities=extraction.detected_codes[:5],
                    suggested_route=infer_change_route(md_excerpt or claim),
                    atom_id=extraction.atom_id,
                )
                submitted, touched = self._route_and_apply_cards([card])
                return IntakeFileReceipt(
                    source_path=str(file_path),
                    file_sha256=file_sha,
                    entry_kind="pdf_report",
                    status="ingested",
                    atoms_submitted=submitted,
                    touched_nodes=tuple(touched),
                    source_tier="broker_report",
                )

            if suffix == ".json":
                raw_json = json.loads(file_path.read_text(encoding="utf-8"))
                if WeChatExportAdapter.looks_like_wechat_export(raw_json):
                    cards = WeChatExportAdapter.parse_export(
                        raw_json, source_id=f"wechat_{file_sha[:12]}"
                    )
                    if not cards:
                        return IntakeFileReceipt(
                            source_path=str(file_path),
                            file_sha256=file_sha,
                            entry_kind="wechat_export",
                            status="filtered_noise",
                            source_tier="social",
                        )
                    submitted, touched = self._route_and_apply_cards(cards)
                    return IntakeFileReceipt(
                        source_path=str(file_path),
                        file_sha256=file_sha,
                        entry_kind="wechat_export",
                        status="ingested",
                        atoms_submitted=submitted,
                        touched_nodes=tuple(touched),
                        source_tier="social",
                    )

                if FeishuBotIntakeAdapter.looks_like_feishu_payload(raw_json):
                    cards = FeishuBotIntakeAdapter.parse_payload(raw_json)
                    if not cards:
                        return IntakeFileReceipt(
                            source_path=str(file_path),
                            file_sha256=file_sha,
                            entry_kind="feishu_bot",
                            status="filtered_noise",
                            source_tier="meeting_note",
                        )
                    submitted, touched = self._route_and_apply_cards(cards)
                    return IntakeFileReceipt(
                        source_path=str(file_path),
                        file_sha256=file_sha,
                        entry_kind="feishu_bot",
                        status="ingested",
                        atoms_submitted=submitted,
                        touched_nodes=tuple(touched),
                        source_tier="meeting_note",
                    )

                # Fallback: structured meeting minutes JSON
                raw_json_text = file_path.read_text(encoding="utf-8", errors="replace")
                res = ingest_meeting_minutes_to_intake(
                    self.wiki_root,
                    raw_json_text,
                    subject=file_path.stem,
                    source_name=file_path.name,
                    apply_one_hop=True,
                )
                one_hop_res = res.get("one_hop_result")
                touched_nodes = (
                    tuple(one_hop_res.touched_nodes)
                    if one_hop_res is not None and hasattr(one_hop_res, "touched_nodes")
                    else ()
                )
                return IntakeFileReceipt(
                    source_path=str(file_path),
                    file_sha256=file_sha,
                    entry_kind="meeting_minutes_json",
                    status="ingested",
                    atoms_submitted=1,
                    touched_nodes=touched_nodes,
                    source_tier="meeting_note",
                )

            # Plain text / Markdown
            raw_text = file_path.read_text(encoding="utf-8", errors="replace")
            if is_noise_text(raw_text, min_chars=16):
                return IntakeFileReceipt(
                    source_path=str(file_path),
                    file_sha256=file_sha,
                    entry_kind="text_note",
                    status="filtered_noise",
                    source_tier="news",
                )

            if _MEETING_HINT_RE.search(f"{file_path.stem}\n{raw_text[:600]}"):
                res = ingest_meeting_minutes_to_intake(
                    self.wiki_root,
                    raw_text,
                    subject=file_path.stem,
                    source_name=file_path.name,
                    apply_one_hop=True,
                )
                one_hop_res = res.get("one_hop_result")
                touched_nodes = (
                    tuple(one_hop_res.touched_nodes)
                    if one_hop_res is not None and hasattr(one_hop_res, "touched_nodes")
                    else ()
                )
                return IntakeFileReceipt(
                    source_path=str(file_path),
                    file_sha256=file_sha,
                    entry_kind="meeting_minutes",
                    status="ingested",
                    atoms_submitted=1,
                    touched_nodes=touched_nodes,
                    source_tier="meeting_note",
                )

            claims = _split_text_into_claims(raw_text, max_claims=4)
            if not claims:
                return IntakeFileReceipt(
                    source_path=str(file_path),
                    file_sha256=file_sha,
                    entry_kind="text_note",
                    status="filtered_noise",
                    source_tier="news",
                )
            classified = classify_research_text(f"{file_path.stem}\n{raw_text[:2000]}")
            sw1 = classified.industries[0] if classified.industries else ""
            file_date = datetime.fromtimestamp(file_path.stat().st_mtime, tz=UTC).strftime(
                "%Y-%m-%d"
            )
            cards = [
                AtomicIntelCard(
                    source_id=f"hotfolder_{file_sha[:12]}",
                    source_tier="news",
                    claim=claim,
                    event_date=file_date,
                    title=file_path.stem,
                    evidence=f"热文件夹导入：{file_path.name}（SHA-256={file_sha[:12]}）",
                    sw1=sw1,
                    themes=(classified.category,) if classified.category else (),
                    entities=tuple(classified.detected_codes[:5]),
                    suggested_route=infer_change_route(claim),
                    atom_id=compute_atom_id(
                        source_id=f"hotfolder_{file_sha[:12]}:{idx}",
                        claim=claim,
                        event_date=file_date,
                        target_hint=sw1 or file_path.stem,
                    ),
                )
                for idx, claim in enumerate(claims)
            ]
            submitted, touched = self._route_and_apply_cards(cards)
            return IntakeFileReceipt(
                source_path=str(file_path),
                file_sha256=file_sha,
                entry_kind="text_note",
                status="ingested",
                atoms_submitted=submitted,
                touched_nodes=tuple(touched),
                source_tier="news",
            )
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            PermissionError,
            RuntimeError,
        ) as exc:
            log.warning("hotfolder_file_intake_failed", path=file_path.name, error=str(exc))
            return IntakeFileReceipt(
                source_path=str(file_path),
                file_sha256=file_sha,
                entry_kind=suffix.lstrip(".") or "unknown",
                status="failed",
                error=str(exc),
            )

    def scan_once(self) -> IntakeBatchReport:
        """Scan hot_folder once, ingest all new supported files with strict 1-Hop & idempotency."""
        if self.require_workdisk_uuid:
            verify_workdisk_volume_uuid(self.wiki_root)
        if not self.hot_folder.is_dir():
            raise FileNotFoundError(f"hot_folder_missing:{self.hot_folder}")

        state = self._load_state()
        processed: dict[str, Any] = state["processed_sha256"]
        files = sorted(
            p
            for p in self.hot_folder.iterdir()
            if p.is_file()
            and not p.name.startswith(".")
            and p.suffix.lower() in SUPPORTED_HOTFOLDER_EXTENSIONS
        )

        receipts: list[IntakeFileReceipt] = []
        ingested = 0
        skipped = 0
        filtered = 0
        failed = 0
        total_atoms = 0
        all_touched: list[str] = []

        for file_path in files:
            file_sha = compute_file_sha256(file_path)
            if file_sha in processed:
                skipped += 1
                receipts.append(
                    IntakeFileReceipt(
                        source_path=str(file_path),
                        file_sha256=file_sha,
                        entry_kind=str(processed[file_sha].get("entry_kind") or "cached"),
                        status="skipped_duplicate",
                    )
                )
                continue

            receipt = self._process_single_file(file_path, file_sha)
            receipts.append(receipt)
            if receipt.status == "ingested":
                ingested += 1
                total_atoms += receipt.atoms_submitted
                for nid in receipt.touched_nodes:
                    if nid not in all_touched:
                        all_touched.append(nid)
                processed[file_sha] = {
                    "filename": file_path.name,
                    "entry_kind": receipt.entry_kind,
                    "atoms": receipt.atoms_submitted,
                    "ingested_at": utc_now_iso(),
                }
                self._save_state(state)
            elif receipt.status == "filtered_noise":
                filtered += 1
                processed[file_sha] = {
                    "filename": file_path.name,
                    "entry_kind": receipt.entry_kind,
                    "status": "filtered_noise",
                    "ingested_at": utc_now_iso(),
                }
                self._save_state(state)
            else:
                failed += 1

        self._save_state(state)
        index_rebuilt = False
        if self.auto_rebuild_index and ingested > 0:
            rebuild_wiki_index(self.wiki_root)
            index_rebuilt = True

        log.info(
            "hotfolder_scan_completed",
            scanned=len(files),
            ingested=ingested,
            skipped=skipped,
            filtered=filtered,
            failed=failed,
            atoms=total_atoms,
        )
        return IntakeBatchReport(
            scanned_files=len(files),
            ingested_files=ingested,
            skipped_duplicates=skipped,
            filtered_noise_files=filtered,
            failed_files=failed,
            total_atoms=total_atoms,
            touched_nodes=tuple(all_touched),
            index_rebuilt=index_rebuilt,
            receipts=receipts,
        )


def watch_hot_folder(
    hot_folder: Path | str,
    wiki_root: Path | str,
    *,
    poll_interval_sec: float = 5.0,
    max_cycles: int = 1,
    require_workdisk_uuid: bool = True,
) -> list[IntakeBatchReport]:
    """Run bounded hot-folder polling cycles (no uncontrolled daemon spawning)."""
    pipeline = HotFolderIntakePipeline(
        hot_folder,
        wiki_root,
        require_workdisk_uuid=require_workdisk_uuid,
    )
    cycles = max(1, int(max_cycles))
    reports: list[IntakeBatchReport] = []
    for idx in range(cycles):
        reports.append(pipeline.scan_once())
        if idx + 1 < cycles and poll_interval_sec > 0:
            time.sleep(poll_interval_sec)
    return reports
