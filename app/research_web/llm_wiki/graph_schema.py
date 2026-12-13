"""Schema, taxonomy, and deterministic YAML frontmatter utilities for research-wiki V2."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal


class _FallbackStructuredLogger:
    """Stdlib structured-log adapter used only when running inside minimal offline venvs."""

    def __init__(self, name: str) -> None:
        self._logger = logging.getLogger(name)

    def _fmt(self, event: str, kwargs: dict[str, Any]) -> str:
        if not kwargs:
            return event
        kv = " ".join(f"{k}={v}" for k, v in kwargs.items())
        return f"{event} {kv}"

    def info(self, event: str, **kwargs: Any) -> None:
        self._logger.info(self._fmt(event, kwargs))

    def warning(self, event: str, **kwargs: Any) -> None:
        self._logger.warning(self._fmt(event, kwargs))

    def error(self, event: str, **kwargs: Any) -> None:
        self._logger.error(self._fmt(event, kwargs))


def get_wiki_logger(name: str) -> Any:
    """Use project core.observability logger in RWB runtime; fall back cleanly in offline venvs."""
    try:
        from core.observability import get_logger

        return get_logger(name)
    except (ImportError, ModuleNotFoundError):
        return _FallbackStructuredLogger(name)


WORKDISK_MOUNT_PREFIX = "/Volumes/WorkDisk"
WORKDISK_EXPECTED_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"

WIKI_DOMAINS: tuple[str, ...] = (
    "00-intake",
    "01-macro",
    "02-strategy",
    "03-industries",
    "04-themes",
    "05-companies",
    "06-methodology",
)

WIKI_DOMAIN_DESCRIPTIONS: dict[str, str] = {
    "00-intake": "统一收件与分拣中转台（daily-briefs / sources / snapshots / derived / dispatch-log.md）",
    "01-macro": "宏观与大类资产专题页（利率、信用流动性、黄金大宗、地缘政策、跨市场机制）",
    "02-strategy": "市场策略与资金博弈页（牛熊周期、赔率×趋势×拥挤度、定价锚、资金画像）",
    "03-industries": "31 个申万一级行业与二级细分行业逻辑页",
    "04-themes": "横切主题与主线催化页（仅存主线逻辑与 [[node_id|名称]] 链接，不复制底层数据）",
    "05-companies": "重点公司三页制（深度一页纸 / 最新变化与核心分歧 / 立场与观点）",
    "06-methodology": "方法论、形态/指标法则、大师验真、经典书籍蒸馏与信源打假红黑榜",
}

SourceTierV2 = Literal[
    "official_filing",
    "datahub_snapshot",
    "broker_report",
    "meeting_note",
    "news",
    "social",
]

EXACT_NUMBER_TIERS: frozenset[str] = frozenset(
    {"official_filing", "datahub_snapshot", "broker_report"}
)

ChangeRoute = Literal["Reinforce", "Marginal_Delta", "Regime_Shift", "Falsified"]

VALID_CHANGE_ROUTES: frozenset[str] = frozenset(
    {"Reinforce", "Marginal_Delta", "Regime_Shift", "Falsified"}
)

NodeType = Literal[
    "company",
    "sw2_industry",
    "sw1_industry",
    "theme",
    "strategy",
    "macro",
    "methodology",
    "source",
    "snapshot",
]

# Strict unidirectional bottom-up DAG rollup hierarchy:
# company (0) -> sw2_industry (1) -> sw1_industry (2) -> theme/strategy/macro (3)
DAG_ROLLUP_LEVEL: dict[str, int] = {
    "company": 0,
    "sw2_industry": 1,
    "sw1_industry": 2,
    "theme": 3,
    "strategy": 3,
    "macro": 3,
    "methodology": 3,
}

# Leaf-writable node types for strict 1-Hop updates
LEAF_WRITABLE_TYPES: frozenset[str] = frozenset(
    {"company", "sw2_industry", "sw1_industry", "macro", "methodology", "theme", "strategy"}
)

# All 31 Shenwan (SW 2021) Level-1 industries with stable node_ids
SW1_INDUSTRIES: tuple[tuple[str, str, str], ...] = (
    ("ind_sw1_agriculture", "801010.SI", "农林牧渔"),
    ("ind_sw1_basic_chemicals", "801030.SI", "基础化工"),
    ("ind_sw1_steel", "801040.SI", "钢铁"),
    ("ind_sw1_nonferrous_metals", "801050.SI", "有色金属"),
    ("ind_sw1_electronics", "801080.SI", "电子"),
    ("ind_sw1_home_appliances", "801110.SI", "家用电器"),
    ("ind_sw1_food_beverage", "801120.SI", "食品饮料"),
    ("ind_sw1_textiles_apparel", "801130.SI", "纺织服饰"),
    ("ind_sw1_light_manufacturing", "801140.SI", "轻工制造"),
    ("ind_sw1_pharmaceuticals", "801150.SI", "医药生物"),
    ("ind_sw1_utilities", "801160.SI", "公用事业"),
    ("ind_sw1_transportation", "801170.SI", "交通运输"),
    ("ind_sw1_real_estate", "801180.SI", "房地产"),
    ("ind_sw1_commercial_trade", "801200.SI", "商贸零售"),
    ("ind_sw1_social_services", "801210.SI", "社会服务"),
    ("ind_sw1_conglomerates", "801230.SI", "综合"),
    ("ind_sw1_building_materials", "801710.SI", "建筑材料"),
    ("ind_sw1_construction_decoration", "801720.SI", "建筑装饰"),
    ("ind_sw1_power_equipment", "801730.SI", "电力设备"),
    ("ind_sw1_defense_military", "801740.SI", "国防军工"),
    ("ind_sw1_computers", "801750.SI", "计算机"),
    ("ind_sw1_media", "801760.SI", "传媒"),
    ("ind_sw1_communications", "801770.SI", "通信"),
    ("ind_sw1_banking", "801780.SI", "银行"),
    ("ind_sw1_nonbank_financials", "801790.SI", "非银金融"),
    ("ind_sw1_automobiles", "801880.SI", "汽车"),
    ("ind_sw1_machinery", "801890.SI", "机械设备"),
    ("ind_sw1_coal", "801950.SI", "煤炭"),
    ("ind_sw1_petroleum_petrochem", "801960.SI", "石油石化"),
    ("ind_sw1_environmental", "801970.SI", "环保"),
    ("ind_sw1_beauty_care", "801980.SI", "美容护理"),
)

SW1_NAME_TO_ID: dict[str, str] = {name: node_id for node_id, _code, name in SW1_INDUSTRIES}
SW1_ID_TO_NAME: dict[str, str] = {node_id: name for node_id, _code, name in SW1_INDUSTRIES}
SW1_NAME_TO_CODE: dict[str, str] = {name: code for _node_id, code, name in SW1_INDUSTRIES}

NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
WIKILINK_PAIR_RE = re.compile(r"\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
FRONTMATTER_BLOCK_RE = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)

ACTIVE_THESIS_HEADER = "## Current Active Thesis"
EVOLUTION_LEDGER_HEADER = "## Thesis Evolution Ledger"
DAG_ROLLUP_START = "<!-- dag-rollup:start -->"
DAG_ROLLUP_END = "<!-- dag-rollup:end -->"


def utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today_str() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def validate_node_id(node_id: str) -> str:
    cleaned = node_id.strip()
    if not NODE_ID_RE.match(cleaned):
        raise ValueError(f"invalid_node_id:{node_id}")
    return cleaned


def allows_exact_numbers(source_tier: str) -> bool:
    return source_tier in EXACT_NUMBER_TIERS


def compute_atom_id(
    *,
    source_id: str,
    claim: str,
    event_date: str = "",
    target_hint: str = "",
) -> str:
    """Deterministic SHA-256 idempotency key for an atomic intelligence card."""
    canonical = "|".join(
        part.strip().lower() for part in (source_id, event_date, target_hint, claim)
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"atom_{digest}"


def format_wikilink(node_id: str, display_name: str | None = None) -> str:
    valid_id = validate_node_id(node_id)
    if display_name and display_name.strip():
        safe_label = display_name.strip().replace("|", "/").replace("]", ")")
        return f"[[{valid_id}|{safe_label}]]"
    return f"[[{valid_id}]]"


def extract_wikilinks(text: str) -> list[tuple[str, str]]:
    """Return list of (target_id, display_label) parsed from [[id|label]] links."""
    results: list[tuple[str, str]] = []
    for raw_target, raw_label in WIKILINK_PAIR_RE.findall(text):
        target = raw_target.strip()
        label = (raw_label or raw_target).strip()
        if target:
            results.append((target, label))
    return results


def _format_yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = "" if value is None else str(value)
    if text == "":
        return '""'
    needs_quote = any(ch in text for ch in (":", "#", "\n", '"', "'", "[", "]", "{", "}", ","))
    if needs_quote or text.strip() != text or text.lower() in {"true", "false", "null", "none"}:
        escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return text


def _parse_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val or val in {'""', "''", "null", "None", "~"}:
        return ""
    if val == "true":
        return True
    if val == "false":
        return False
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        inner = val[1:-1]
        if val.startswith('"'):
            return inner.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        return inner
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val


def dump_frontmatter(meta: dict[str, Any]) -> str:
    """Serialize metadata dict to deterministic YAML frontmatter without external deps."""
    lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, (list, tuple)):
            if not value:
                lines.append(f"{key}: []")
            else:
                lines.append(f"{key}:")
                for item in value:
                    lines.append(f"  - {_format_yaml_scalar(item)}")
        else:
            lines.append(f"{key}: {_format_yaml_scalar(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Parse YAML frontmatter block and return (metadata, markdown_body)."""
    match = FRONTMATTER_BLOCK_RE.match(text)
    if not match:
        return {}, text
    raw_yaml = match.group(1)
    body = text[match.end() :]
    meta: dict[str, Any] = {}
    current_list_key: str | None = None
    for line in raw_yaml.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if current_list_key is not None and re.match(r"^\s+-\s+", line):
            item_raw = re.sub(r"^\s+-\s+", "", line, count=1)
            meta[current_list_key].append(_parse_yaml_scalar(item_raw))
            continue
        current_list_key = None
        if ":" not in line:
            continue
        key, raw_val = line.split(":", 1)
        key = key.strip()
        val_str = raw_val.strip()
        if val_str == "":
            meta[key] = []
            current_list_key = key
        elif val_str == "[]":
            meta[key] = []
        elif val_str.startswith("[") and val_str.endswith("]"):
            inner = val_str[1:-1].strip()
            if not inner:
                meta[key] = []
            else:
                parts = [p.strip() for p in inner.split(",") if p.strip()]
                meta[key] = [_parse_yaml_scalar(p) for p in parts]
        else:
            meta[key] = _parse_yaml_scalar(val_str)
    return meta, body


def check_shallow_depth(root: Path, file_path: Path) -> int:
    """Return directory depth relative to vault root (0=root, 1=domain/, 2=domain/sub/)."""
    rel = file_path.resolve().relative_to(root.resolve())
    return len(rel.parts) - 1


@dataclass(frozen=True)
class AtomicIntelCard:
    """Normalized atomic intelligence item routed through 00-intake/."""

    source_id: str
    source_tier: SourceTierV2
    claim: str
    event_date: str = ""
    title: str = ""
    evidence: str = ""
    sw1: str = ""
    sw2: str = ""
    themes: tuple[str, ...] = ()
    entities: tuple[str, ...] = ()
    suggested_route: ChangeRoute = "Reinforce"
    atom_id: str = ""

    def resolved_atom_id(self) -> str:
        if self.atom_id.strip():
            return self.atom_id.strip()
        return compute_atom_id(
            source_id=self.source_id,
            claim=self.claim,
            event_date=self.event_date,
            target_hint=",".join(self.entities) or self.sw2 or self.sw1,
        )


@dataclass(frozen=True)
class ThesisUpdateResult:
    """Receipt returned after a strict 1-Hop leaf update."""

    atom_id: str
    route: ChangeRoute
    hop_count: int
    touched_nodes: tuple[str, ...]
    skipped_idempotent: tuple[str, ...] = ()
    snapshot_paths: tuple[str, ...] = ()
    new_eras: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RollupSummary:
    """Receipt returned after weekly bottom-up unidirectional DAG rollup."""

    as_of: str
    levels_processed: tuple[int, ...]
    updated_nodes: tuple[str, ...]
    edges_traversed: int


@dataclass(frozen=True)
class SearchHit:
    """Dual-track SQLite metadata + FTS5 search hit."""

    node_id: str
    title: str
    rel_path: str
    domain: str
    node_type: str
    sw1: str
    sw2: str
    themes: tuple[str, ...]
    entities: tuple[str, ...]
    active_era: str
    status: str
    rank: float
    snippet: str = ""


@dataclass(frozen=True)
class GraphAuditReport:
    """Comprehensive read-only audit report for research-wiki V2."""

    passed: bool
    node_count: int
    edge_count: int
    dangling_links: list[str] = field(default_factory=list)
    orphan_nodes: list[str] = field(default_factory=list)
    duplicate_node_ids: list[str] = field(default_factory=list)
    depth_violations: list[str] = field(default_factory=list)
    missing_dual_zone: list[str] = field(default_factory=list)
    stale_eras: list[str] = field(default_factory=list)
