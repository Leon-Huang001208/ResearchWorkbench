"""Cross-platform structured meeting minutes parser (refactored from GJ tencent-meeting-minutes)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.research_web.llm_wiki.graph_schema import (
    AtomicIntelCard,
    compute_atom_id,
    dump_frontmatter,
    get_wiki_logger,
    utc_now_iso,
    utc_today_str,
)
from app.research_web.llm_wiki.graph_vault import (
    apply_one_hop_update,
    submit_intake_atom,
    verify_workdisk_volume_uuid,
)
from app.research_web.research_skills.kb_classify import (
    classify_research_text,
    route_atom_to_leaf_nodes,
)

log = get_wiki_logger(__name__)

_TMSPEECH_LINE_RE = re.compile(
    r"^(?:\[)?(\d{1,2}:\d{2}(?::\d{2})?)(?:\])?\s*(?:([^：:]{1,20})[：:]\s*)?(.*)$"
)
_QA_EXPLICIT_Q_RE = re.compile(r"^(?:Q\d*|问|提问)[：:\s]+(.+)", re.IGNORECASE)
_QA_ROLE_Q_RE = re.compile(r"^(?:主持人|分析师)[：:\s]+(.+)")
_QA_ANSWER_RE = re.compile(r"^(?:A\d*|答|回答|管理层|嘉宾|董秘|专家)[：:\s]+(.+)", re.IGNORECASE)
_ACTION_ITEM_RE = re.compile(r"(?:待办|跟进|下一步|重点跟踪|验证|核实|关注)[：:\s]*(.+)")
_MD_TABLE_KV_RE = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|$")


@dataclass(frozen=True)
class MeetingQaItem:
    question: str
    answer: str


@dataclass(frozen=True)
class MeetingMinutesRecord:
    """Normalized meeting minutes record strictly tagged as `meeting_note` (non-filing tier)."""

    doc_id: str
    atom_id: str
    meeting_code: str
    subject: str
    host: str
    meeting_date: str
    duration_minutes: int
    source_format: str
    speakers: tuple[str, ...]
    qa_pairs: tuple[MeetingQaItem, ...]
    key_points: tuple[str, ...]
    action_items: tuple[str, ...]
    sw1: str
    detected_codes: tuple[str, ...]
    verbatim_transcript: str
    source_tier: str = "meeting_note"


def _extract_from_json_payload(raw_content: str) -> dict[str, Any] | None:
    stripped = raw_content.strip()
    if not stripped.startswith(("{", "[")):
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        return parsed[0]
    return None


def parse_meeting_minutes(
    raw_content: str,
    *,
    meeting_code: str = "",
    subject: str = "",
    host: str = "",
    meeting_date: str = "",
    duration_minutes: int = 0,
    source_name: str = "",
) -> MeetingMinutesRecord:
    """Parse TMSpeech log / raw Markdown / JSON / plain transcript while preserving verbatim text."""
    if not raw_content or not raw_content.strip():
        raise ValueError("meeting_minutes_empty")

    resolved_code = meeting_code.strip()
    resolved_subject = subject.strip()
    resolved_host = host.strip()
    resolved_date = meeting_date.strip()
    resolved_duration = duration_minutes
    source_format = "plain_text"
    transcript_body = raw_content.strip()

    json_obj = _extract_from_json_payload(raw_content)
    if json_obj is not None:
        source_format = "json_meeting"
        resolved_code = resolved_code or str(
            json_obj.get("meeting_code") or json_obj.get("id") or ""
        )
        resolved_subject = resolved_subject or str(
            json_obj.get("subject") or json_obj.get("title") or source_name or "会议纪要"
        )
        resolved_host = resolved_host or str(
            json_obj.get("host") or json_obj.get("organizer") or json_obj.get("broker") or ""
        )
        resolved_date = (
            resolved_date or str(json_obj.get("meeting_date") or json_obj.get("date") or "")[:10]
        )
        raw_transcript = (
            json_obj.get("transcript")
            or json_obj.get("content")
            or json_obj.get("text")
            or json.dumps(json_obj, ensure_ascii=False, indent=2)
        )
        transcript_body = str(raw_transcript).strip()
    elif "## 会议转录内容" in raw_content:
        source_format = "raw_markdown"
        header_part, body_part = raw_content.split("## 会议转录内容", 1)
        transcript_body = body_part.strip()
        for line in header_part.splitlines():
            m = _MD_TABLE_KV_RE.match(line.strip())
            if not m:
                continue
            k, v = m.group(1).strip(), m.group(2).strip()
            if "会议号" in k and not resolved_code:
                resolved_code = v
            elif "主题" in k and not resolved_subject:
                resolved_subject = v
            elif ("发起人" in k or "主持人" in k) and not resolved_host:
                resolved_host = v
            elif "日期" in k and not resolved_date:
                resolved_date = v[:10]
            elif "时长" in k and resolved_duration == 0:
                nums = re.findall(r"\d+", v)
                if nums:
                    resolved_duration = int(nums[0])
    else:
        ts_hits = sum(
            1 for ln in raw_content.splitlines()[:30] if _TMSPEECH_LINE_RE.match(ln.strip())
        )
        if ts_hits >= 2:
            source_format = "tmspeech_log"

    if not resolved_subject:
        first_line = next(
            (ln.strip("# ").strip() for ln in transcript_body.splitlines() if ln.strip()), ""
        )
        resolved_subject = source_name or first_line[:60] or "未命名会议纪要"
    if not resolved_date:
        date_m = re.search(r"(202\d[-/.]\d{1,2}[-/.]\d{1,2})", raw_content[:1000])
        resolved_date = (
            date_m.group(1).replace("/", "-").replace(".", "-") if date_m else utc_today_str()
        )

    speakers: list[str] = []
    qa_pairs: list[MeetingQaItem] = []
    key_points: list[str] = []
    action_items: list[str] = []
    pending_q: str | None = None

    for raw_line in transcript_body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        ts_match = _TMSPEECH_LINE_RE.match(line)
        clean_line = line
        if ts_match:
            speaker = (ts_match.group(2) or "").strip()
            utterance = (ts_match.group(3) or "").strip()
            if speaker and speaker not in speakers:
                speakers.append(speaker)
            clean_line = f"{speaker}：{utterance}" if speaker else utterance

        q_match = _QA_EXPLICIT_Q_RE.match(clean_line)
        if not q_match:
            role_m = _QA_ROLE_Q_RE.match(clean_line)
            if role_m and ("?" in role_m.group(1) or "？" in role_m.group(1)):
                q_match = role_m
        a_match = _QA_ANSWER_RE.match(clean_line)
        if q_match:
            if pending_q:
                qa_pairs.append(MeetingQaItem(question=pending_q, answer="（待补充回答）"))
            pending_q = q_match.group(1).strip()
        elif a_match and pending_q:
            qa_pairs.append(MeetingQaItem(question=pending_q, answer=a_match.group(1).strip()))
            pending_q = None
        else:
            act_match = _ACTION_ITEM_RE.search(clean_line)
            if act_match and len(action_items) < 10:
                action_items.append(act_match.group(1).strip())
            if len(clean_line) >= 16 and len(key_points) < 8:
                key_points.append(clean_line[:180])

    if pending_q:
        qa_pairs.append(MeetingQaItem(question=pending_q, answer="（待补充回答）"))

    digest = hashlib.sha256(
        f"{resolved_code}|{resolved_date}|{resolved_subject}|{transcript_body}".encode()
    ).hexdigest()[:16]
    doc_id = f"mtg_{digest}"
    atom_id = compute_atom_id(
        source_id=doc_id,
        claim=f"{resolved_subject}: {key_points[0] if key_points else transcript_body[:120]}",
        event_date=resolved_date,
        target_hint=resolved_code or resolved_subject,
    )

    classified = classify_research_text(f"{resolved_subject}\n{transcript_body[:4000]}")
    sw1 = classified.industries[0] if classified.industries else ""

    log.info(
        "meeting_minutes_parsed",
        doc_id=doc_id,
        source_format=source_format,
        qa_count=len(qa_pairs),
        speakers=len(speakers),
        sw1=sw1,
    )
    return MeetingMinutesRecord(
        doc_id=doc_id,
        atom_id=atom_id,
        meeting_code=resolved_code,
        subject=resolved_subject,
        host=resolved_host,
        meeting_date=resolved_date,
        duration_minutes=resolved_duration,
        source_format=source_format,
        speakers=tuple(speakers),
        qa_pairs=tuple(qa_pairs),
        key_points=tuple(key_points),
        action_items=tuple(action_items),
        sw1=sw1,
        detected_codes=tuple(classified.detected_codes),
        verbatim_transcript=transcript_body,
        source_tier="meeting_note",
    )


def ingest_meeting_minutes_to_intake(
    vault_root: Path,
    raw_content: str,
    *,
    meeting_code: str = "",
    subject: str = "",
    host: str = "",
    meeting_date: str = "",
    duration_minutes: int = 0,
    source_name: str = "",
    apply_one_hop: bool = False,
    target_node_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Structure a meeting transcript and write provenance card + atomic intel into 00-intake/."""
    verify_workdisk_volume_uuid(vault_root)
    record = parse_meeting_minutes(
        raw_content,
        meeting_code=meeting_code,
        subject=subject,
        host=host,
        meeting_date=meeting_date,
        duration_minutes=duration_minutes,
        source_name=source_name,
    )

    sources_dir = vault_root / "00-intake" / "sources"
    sources_dir.mkdir(parents=True, exist_ok=True)
    card_path = sources_dir / f"{record.doc_id}.md"

    meta: dict[str, Any] = {
        "id": record.doc_id,
        "atom_id": record.atom_id,
        "title": f"会议纪要：{record.subject}",
        "domain": "00-intake",
        "node_type": "source",
        "source_tier": "meeting_note",
        "allows_exact_numbers": False,
        "meeting_code": record.meeting_code,
        "host": record.host,
        "meeting_date": record.meeting_date,
        "duration_minutes": record.duration_minutes,
        "source_format": record.source_format,
        "sw1": record.sw1,
        "sw2": "",
        "themes": [],
        "entities": list(record.detected_codes),
        "updated_at": utc_now_iso(),
    }

    lines = [
        f"# 会议纪要：{record.subject}",
        "",
        "> [!NOTE] 信源分级：`meeting_note`（仅提取机制、逻辑与多空观点，严禁直接引作财务定数）。",
        "",
        "| 字段 | 内容 |",
        "| :--- | :--- |",
        f"| 会议号 | {record.meeting_code or '—'} |",
        f"| 发起人/机构 | {record.host or '—'} |",
        f"| 日期 | {record.meeting_date} |",
        f"| 时长(分) | {record.duration_minutes or '—'} |",
        f"| 申万一级 | {record.sw1 or '未分类'} |",
        f"| 识别证券代码 | {', '.join(record.detected_codes) or '无'} |",
        f"| 原子 ID | `{record.atom_id}` |",
        "",
    ]
    if record.key_points:
        lines.append("## 核心要点（逻辑与观点）")
        for pt in record.key_points:
            lines.append(f"- {pt}")
        lines.append("")
    if record.qa_pairs:
        lines.append("## Q&A 问答记录")
        for idx, qa in enumerate(record.qa_pairs, start=1):
            lines.append(f"### Q{idx}: {qa.question}")
            lines.append(f"- **A{idx}**: {qa.answer}")
            lines.append("")
    if record.action_items:
        lines.append("## 后续跟踪与验证项")
        for item in record.action_items:
            lines.append(f"- {item}")
        lines.append("")
    lines.extend(
        [
            "## 原始转录全文（完整保留，不删减不歪曲）",
            "",
            record.verbatim_transcript,
            "",
        ]
    )
    card_path.write_text(dump_frontmatter(meta) + "\n" + "\n".join(lines), encoding="utf-8")

    route_plan = route_atom_to_leaf_nodes(f"{record.subject}\n{record.verbatim_transcript[:2000]}")
    claim_summary = f"[会议纪要] {record.subject}：" + (
        record.key_points[0] if record.key_points else record.verbatim_transcript[:140]
    )
    atom = AtomicIntelCard(
        source_id=record.doc_id,
        source_tier="meeting_note",
        claim=claim_summary,
        event_date=record.meeting_date,
        title=record.subject,
        evidence=f"Q&A {len(record.qa_pairs)} 组，详见 00-intake/sources/{record.doc_id}.md",
        sw1=record.sw1,
        themes=route_plan.themes,
        entities=record.detected_codes,
        suggested_route=route_plan.suggested_route,
        atom_id=record.atom_id,
    )
    intake_receipt = submit_intake_atom(vault_root, atom)

    update_receipt = None
    if apply_one_hop:
        targets = list(target_node_ids or route_plan.target_node_ids)
        if targets:
            update_receipt = apply_one_hop_update(
                vault_root,
                atom,
                targets,
                route=route_plan.suggested_route,
            )

    return {
        "record": record,
        "card_path": str(card_path),
        "intake_receipt": intake_receipt,
        "route_plan": route_plan,
        "one_hop_receipt": update_receipt,
    }
