"""Anti-avalanche, reclassifiable research-wiki V2 graph kernel."""

from __future__ import annotations

import plistlib
import re
import subprocess
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .graph_schema import (
    ACTIVE_THESIS_HEADER,
    DAG_ROLLUP_END,
    DAG_ROLLUP_LEVEL,
    DAG_ROLLUP_START,
    EVOLUTION_LEDGER_HEADER,
    LEAF_WRITABLE_TYPES,
    SW1_INDUSTRIES,
    SW1_NAME_TO_ID,
    VALID_CHANGE_ROUTES,
    WIKI_DOMAIN_DESCRIPTIONS,
    WIKI_DOMAINS,
    WORKDISK_EXPECTED_UUID,
    WORKDISK_MOUNT_PREFIX,
    AtomicIntelCard,
    ChangeRoute,
    GraphAuditReport,
    RollupSummary,
    ThesisUpdateResult,
    allows_exact_numbers,
    check_shallow_depth,
    dump_frontmatter,
    extract_wikilinks,
    format_wikilink,
    get_wiki_logger,
    split_frontmatter,
    utc_now_iso,
    utc_today_str,
    validate_node_id,
)
from .wiki_index import (
    DEFAULT_INDEX_FILENAME,
    is_atom_applied,
    rebuild_wiki_index,
    record_applied_atom,
)

log = get_wiki_logger(__name__)

_ERA_NUM_RE = re.compile(r"^Era-(\d+)$")

_CORE_SEED_NODES: tuple[dict[str, Any], ...] = (
    {
        "node_id": "macro_us_fed",
        "title": "美联储利率与全球美元流动性",
        "domain": "01-macro",
        "node_type": "macro",
        "active_thesis": "跟踪 FOMC 降息节奏、美债实际利率与美元指数，对 A 股成长风格和贵金属定价形成外生流动性锚。",
        "era_driver": "美国核心通胀黏性与就业降温博弈决定降息斜率",
        "valuation_anchor": "10Y 美债实际利率 (TIPS) 与中美 10Y 利差",
        "invalidation_rule": "美国通胀二次反弹迫使美联储重启加息周期",
        "links": [
            ("macro_gold_cb", "央行购金与黄金定价"),
            ("strat_regime_cycle", "牛熊与泡沫五阶段框架"),
        ],
    },
    {
        "node_id": "macro_cn_credit",
        "title": "中国信用周期与流动性环境",
        "domain": "01-macro",
        "node_type": "macro",
        "active_thesis": "以社融存量同比、M1-M2 剪刀差与财政赤字发力节奏跟踪国内信用扩张斜率，判定顺周期与红利切换。",
        "era_driver": "财政化债与结构性宽信用对冲地产去杠杆",
        "valuation_anchor": "M1-M2 剪刀差、10Y 国债收益率与股债性价比 ERP",
        "invalidation_rule": "社融增速连续 2 个季度跌破名义 GDP 目标且 M1 持续负增长",
        "links": [
            ("strat_regime_cycle", "牛熊与泡沫五阶段框架"),
            ("theme_dividend_lowvol", "红利低波与央国企价值重估"),
        ],
    },
    {
        "node_id": "macro_gold_cb",
        "title": "央行购金与黄金定价框架",
        "domain": "01-macro",
        "node_type": "macro",
        "active_thesis": "黄金定价由传统 TIPS 实际利率单一锚切换为「全球央行去美元化购金 + 地缘风险溢价 + 实际利率」双锚共振。",
        "era_driver": "新兴市场央行持续增持黄金与美债信用溢价重估",
        "valuation_anchor": "COMEX 黄金 / TIPS 残差、全球央行季度净购金吨数",
        "invalidation_rule": "主要央行转为连续净抛售且美国财政赤字大幅收敛",
        "links": [
            ("macro_us_fed", "美联储利率与全球美元流动性"),
            ("ind_sw1_nonferrous_metals", "有色金属"),
        ],
    },
    {
        "node_id": "strat_regime_cycle",
        "title": "牛熊与泡沫五阶段框架",
        "domain": "02-strategy",
        "node_type": "strategy",
        "active_thesis": "结合市场宽度、股债性价比 ERP、成交额分位与杠杆热度划分市场土壤，驱动动态框架开关与仓位上限。",
        "era_driver": "流动性改善与政策底共振推动风险偏好阶段性修复",
        "valuation_anchor": "全 A ERP 分位、20 日均成交额、两融余额占比",
        "invalidation_rule": "全 A 成交额跌破地量阈值且跌破长期趋势线触发防守模式",
        "links": [
            ("macro_cn_credit", "中国信用周期与流动性环境"),
            ("strat_odds_trend_crowding", "赔率×趋势×拥挤度轮动框架"),
        ],
    },
    {
        "node_id": "strat_odds_trend_crowding",
        "title": "赔率×趋势×拥挤度轮动框架",
        "domain": "02-strategy",
        "node_type": "strategy",
        "active_thesis": "以估值/预期差衡量赔率、景气/相对强弱衡量趋势、成交占比/换手分位衡量拥挤度，避免高位踩踏。",
        "era_driver": "A 股行业轮动加速，高拥挤度赛道回调风险远高于低位赔率赛道",
        "valuation_anchor": "行业成交额占比 90% 分位警戒线、PE/PB 历史分位",
        "invalidation_rule": "极端单边趋势行情中拥挤度持续钝化超过 60 个交易日",
        "links": [("strat_regime_cycle", "牛熊与泡沫五阶段框架")],
    },
    {
        "node_id": "theme_ai_compute",
        "title": "AI 算力链与云厂资本开支",
        "domain": "04-themes",
        "node_type": "theme",
        "themes": ["theme_ai_compute"],
        "active_thesis": "聚焦北美云厂 CapEx 与国产算力自主可控双主线，通过光模块、PCB、服务器及 HBM 景气交叉验证订单兑现度。",
        "era_driver": "推理与多模态训练算力需求共振推动 800G/1.6T 放量",
        "valuation_anchor": "北美四大云厂季度 CapEx 增速、龙头 Forward PE",
        "invalidation_rule": "北美云厂连续两个季度下修年度 CapEx 指引且 AI 应用变现证伪",
        "links": [
            ("ind_sw1_communications", "通信"),
            ("ind_sw1_electronics", "电子"),
            ("ind_sw1_computers", "计算机"),
        ],
    },
    {
        "node_id": "theme_dividend_lowvol",
        "title": "红利低波与央国企价值重估",
        "domain": "04-themes",
        "node_type": "theme",
        "themes": ["theme_dividend_lowvol"],
        "active_thesis": "低利率资产荒背景下，自由现金流稳定、分红率可验证的高股息资产充当组合底仓与熊市防御盾。",
        "era_driver": "无风险利率下行与险资长钱增配高股息资产",
        "valuation_anchor": "股息率减 10Y 国债收益率利差 (Dividend Spread)",
        "invalidation_rule": "长端国债利率快速上行超 80bp 或核心标的自由现金流恶化削减分红",
        "links": [
            ("ind_sw1_banking", "银行"),
            ("ind_sw1_utilities", "公用事业"),
            ("ind_sw1_coal", "煤炭"),
            ("macro_cn_credit", "中国信用周期与流动性环境"),
        ],
    },
    {
        "node_id": "meth_pit_rules",
        "title": "严格 PIT 时间因果与防雪崩知识铁律",
        "domain": "06-methodology",
        "node_type": "methodology",
        "active_thesis": "所有事实按 business_date + available_at + pit_basis 留痕；知识页严格 1-Hop 单跳写入 + 周度单向 DAG 汇总。",
        "era_driver": "杜绝未来函数、事后编造和链式更新雪崩",
        "valuation_anchor": "样本外单次释放门禁 (quant_audit R1-R10) 与 T+60 观点验真",
        "invalidation_rule": "不适用（永久工程铁律）",
        "links": [("strat_regime_cycle", "牛熊与泡沫五阶段框架")],
    },
    {
        "node_id": "meth_xhs_audit",
        "title": "社媒与卖方信源分级打假档案",
        "domain": "06-methodology",
        "node_type": "methodology",
        "active_thesis": "严格区分正式披露/DataHub/研报与纪要/新闻/社媒；非正式信源仅提取机制与情绪温度，严禁直接引用作财务定数。",
        "era_driver": "治理社媒回测幸存者偏差与口水快讯噪声",
        "valuation_anchor": "各信源真实 PIT 胜率与 crawl_gap 披露完整度",
        "invalidation_rule": "不适用（持续审计档案）",
        "links": [("meth_pit_rules", "严格 PIT 时间因果与防雪崩知识铁律")],
    },
)


def verify_workdisk_volume_uuid(target_path: Path) -> None:
    """Enforce APFS Volume UUID identity before writing anywhere under /Volumes/WorkDisk."""
    resolved = str(target_path.expanduser().resolve())
    if not resolved.startswith(WORKDISK_MOUNT_PREFIX):
        return
    mount = Path(WORKDISK_MOUNT_PREFIX)
    if not mount.is_dir():
        raise RuntimeError(f"workdisk_not_mounted:{WORKDISK_MOUNT_PREFIX}")
    proc = subprocess.run(
        ["/usr/sbin/diskutil", "info", "-plist", WORKDISK_MOUNT_PREFIX],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"workdisk_diskutil_failed:{proc.stderr.decode('utf-8', 'replace')}")
    info = plistlib.loads(proc.stdout)
    uuid_val = str(info.get("VolumeUUID") or "").strip()
    fs_type = str(info.get("FilesystemType") or info.get("FilesystemName") or "").lower()
    if uuid_val != WORKDISK_EXPECTED_UUID or "apfs" not in fs_type:
        raise RuntimeError(
            f"workdisk_identity_mismatch:uuid={uuid_val},expected={WORKDISK_EXPECTED_UUID},fs={fs_type}"
        )


def _append_dispatch_log(root: Path, action: str, detail: str) -> None:
    log_path = root / "00-intake" / "dispatch-log.md"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if not log_path.exists():
        log_path.write_text("# Intake Dispatch Log\n\n", encoding="utf-8")
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(f"- `{utc_now_iso()}` **{action}**: {detail}\n")


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    if not cleaned or cleaned in {".", ".."}:
        raise ValueError(f"invalid_filename:{name}")
    return cleaned


def _render_dual_zone_body(
    *,
    title: str,
    active_thesis: str,
    era_id: str,
    era_start: str,
    era_driver: str,
    valuation_anchor: str,
    invalidation_rule: str,
    links: list[tuple[str, str]] | None = None,
) -> str:
    links_line = " ".join(format_wikilink(dst, lbl) for dst, lbl in (links or []))
    lines = [
        f"# {title}",
        "",
        ACTIVE_THESIS_HEADER,
        "",
        f"- **当前范式 (`active_era`)**: `{era_id}`（起始：{era_start}）",
        f"- **核心活逻辑**: {active_thesis.strip()}",
        f"- **主导驱动**: {era_driver.strip() or '待补充核心驱动'}",
        f"- **估值与定价锚**: {valuation_anchor.strip() or '待补充估值锚'}",
        f"- **失效底线**: {invalidation_rule.strip() or '待补充证伪条件'}",
        "- **强化证据计数**: `1`",
        "",
        "### 最新边际变化与核心分歧",
        "- （暂无新增边际分歧）",
        "",
    ]
    if links_line:
        lines.extend(["### 关联节点", f"- {links_line}", ""])
    lines.extend(
        [
            DAG_ROLLUP_START,
            "### 周度自下而上汇总（DAG Rollup）",
            "- （待周度单向 DAG 任务汇总）",
            DAG_ROLLUP_END,
            "",
            EVOLUTION_LEDGER_HEADER,
            "",
            f"### {era_id}（{era_start} ~ Present | status: ACTIVE）",
            f"- **核心驱动**: {era_driver.strip() or active_thesis.strip()}",
            f"- **估值锚**: {valuation_anchor.strip() or '待补充'}",
            f"- **失效条件**: {invalidation_rule.strip() or '待补充'}",
            "- **演变记录**:",
            f"  - `{era_start}` [Init] 初始化逻辑基线。",
            "",
        ]
    )
    return "\n".join(lines)


def init_research_wiki(
    root: Path,
    *,
    dry_run: bool = True,
    seed_sw1: bool = True,
    build_index: bool = True,
) -> dict[str, Any]:
    """Initialize 2-layer shallow research-wiki skeleton, 31 SW1 industry nodes, and SQLite index."""
    planned_dirs = [root / domain for domain in WIKI_DOMAINS] + [
        root / "00-intake" / "daily-briefs",
        root / "00-intake" / "sources",
        root / "00-intake" / "snapshots",
        root / "00-intake" / "derived",
    ]
    schema_md = (
        "# Research Wiki V2 Schema（防雪崩、可重构投研知识图谱）\n\n"
        "## 1. 浅目录结构（最多 2 层）\n"
        + "\n".join(f"- `{d}/`: {WIKI_DOMAIN_DESCRIPTIONS[d]}" for d in WIKI_DOMAINS)
        + "\n\n"
        "## 2. 稳定 ID 与零断链原则\n"
        "- 每页 YAML frontmatter 强制包含全局不变短 `id`（`node_id`）及 `sw1` / `sw2` / `themes` / `entities` 多维分类。\n"
        "- 全库所有链接统一写为 `[[node_id|显示名]]`，严禁写死目录路径；调整分类只改 YAML 并重建 `wiki_index.sqlite`。\n\n"
        "## 3. 双区结构与 4 选 1 变更路由\n"
        f"- 上半区 `{ACTIVE_THESIS_HEADER}` 记录当下活逻辑、估值锚、分歧与失效底线。\n"
        f"- 下半区 `{EVOLUTION_LEDGER_HEADER}` 只追加不删改，按 Era 卡片记录范式演变。\n"
        "- 变更路由：`Reinforce` / `Marginal_Delta` / `Regime_Shift`（自动落 `00-intake/snapshots/` 快照）/ `Falsified`。\n\n"
        "## 4. 防雪崩写入纪律\n"
        "- 所有外部输入先入 `00-intake/`，分配唯一哈希 `atom_id` 幂等锁。\n"
        "- 日度更新严格执行 **1-Hop 单跳写入**（单条原子情报仅写 1~2 个叶子页，绝不沿 `[[wikilink]]` 级联）。\n"
        "- 上层汇总仅由周度 **单向 DAG 任务**自下而上更新（`公司 -> 二级行业 -> 一级行业 -> 主题/策略`）。\n"
    )
    planned_files = {
        root / "SCHEMA.md": schema_md,
        root / "00-intake" / "dispatch-log.md": "# Intake Dispatch Log\n\n",
        root / "index.md": "# Research Wiki V2 Index\n\n",
    }
    if dry_run:
        return {
            "dry_run": True,
            "root": str(root),
            "directories": [str(d) for d in planned_dirs],
            "files": [str(p) for p in planned_files],
            "seed_sw1_count": len(SW1_INDUSTRIES) if seed_sw1 else 0,
        }

    verify_workdisk_volume_uuid(root)
    for directory in planned_dirs:
        directory.mkdir(parents=True, exist_ok=True)
    created_files: list[str] = []
    for path, content in planned_files.items():
        if not path.exists():
            path.write_text(content, encoding="utf-8")
            created_files.append(str(path))

    seeded_nodes: list[str] = []
    if seed_sw1:
        for node_id, sw1_code, sw1_name in SW1_INDUSTRIES:
            target = root / "03-industries" / f"{node_id}.md"
            if not target.exists():
                create_wiki_node(
                    root,
                    node_id=node_id,
                    title=f"{sw1_name}（申万一级 {sw1_code}）",
                    domain="03-industries",
                    node_type="sw1_industry",
                    active_thesis=f"跟踪申万一级行业「{sw1_name}」({sw1_code}) 供需周期、盈利预期差与细分龙头景气变化。",
                    sw1=sw1_name,
                    entities=[sw1_code],
                    era_driver="行业供需格局与政策/技术周期交替驱动",
                    valuation_anchor="申万一级 PE/PB 历史分位与 ROE 趋势",
                    invalidation_rule="行业核心景气指标连续两个季度低于预期且产能过剩加剧",
                    links=[("strat_odds_trend_crowding", "赔率×趋势×拥挤度轮动框架")],
                    rebuild_index=False,
                )
                seeded_nodes.append(node_id)

        for spec in _CORE_SEED_NODES:
            target = root / spec["domain"] / f"{spec['node_id']}.md"
            if not target.exists():
                create_wiki_node(
                    root,
                    node_id=spec["node_id"],
                    title=spec["title"],
                    domain=spec["domain"],
                    node_type=spec["node_type"],
                    active_thesis=spec["active_thesis"],
                    themes=spec.get("themes", []),
                    era_driver=spec.get("era_driver", ""),
                    valuation_anchor=spec.get("valuation_anchor", ""),
                    invalidation_rule=spec.get("invalidation_rule", ""),
                    links=spec.get("links", []),
                    rebuild_index=False,
                )
                seeded_nodes.append(spec["node_id"])

    _refresh_root_index_md(root)
    index_stats = rebuild_wiki_index(root) if build_index else None
    log.info(
        "research_wiki_v2_initialized",
        root=str(root),
        created_files=len(created_files),
        seeded_nodes=len(seeded_nodes),
    )
    return {
        "dry_run": False,
        "root": str(root),
        "created_files": created_files,
        "seeded_nodes": seeded_nodes,
        "index_stats": index_stats,
    }


def _find_all_node_files(root: Path) -> dict[str, Path]:
    """Scan all shallow domain directories and return {node_id: path}."""
    registry: dict[str, Path] = {}
    for domain in WIKI_DOMAINS:
        domain_dir = root / domain
        if not domain_dir.is_dir():
            continue
        candidates = (
            [p for sub in ("sources", "snapshots") for p in (domain_dir / sub).glob("*.md")]
            if domain == "00-intake"
            else list(domain_dir.rglob("*.md"))
        )
        for md in sorted(candidates):
            meta, _ = split_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
            nid = str(meta.get("id") or "").strip()
            if nid:
                registry[nid] = md
    return registry


def _locate_node_file(root: Path, node_id: str) -> Path:
    valid = validate_node_id(node_id)
    registry = _find_all_node_files(root)
    if valid not in registry:
        raise FileNotFoundError(f"wiki_node_not_found:{valid}")
    return registry[valid]


def _refresh_root_index_md(root: Path) -> None:
    lines = ["# Research Wiki V2 Index", ""]
    for domain in WIKI_DOMAINS:
        if domain == "00-intake":
            continue
        domain_dir = root / domain
        if not domain_dir.is_dir():
            continue
        entries: list[str] = []
        for md in sorted(domain_dir.rglob("*.md")):
            meta, _ = split_frontmatter(md.read_text(encoding="utf-8", errors="replace"))
            nid = str(meta.get("id") or "").strip()
            title = str(meta.get("title") or md.stem).strip()
            if nid:
                entries.append(f"- {format_wikilink(nid, title)}")
        if entries:
            lines.append(f"## {domain}")
            lines.extend(entries)
            lines.append("")
    (root / "index.md").write_text("\n".join(lines), encoding="utf-8")


def create_wiki_node(
    root: Path,
    *,
    node_id: str,
    title: str,
    domain: str,
    node_type: str,
    active_thesis: str,
    sw1: str = "",
    sw2: str = "",
    themes: list[str] | None = None,
    entities: list[str] | None = None,
    aliases: list[str] | None = None,
    links: list[tuple[str, str]] | None = None,
    subdir: str | None = None,
    filename: str | None = None,
    era_id: str = "Era-1",
    era_driver: str = "",
    valuation_anchor: str = "",
    invalidation_rule: str = "",
    as_of: str | None = None,
    rebuild_index: bool = False,
) -> Path:
    """Create a dual-zone research-wiki node under a strictly <=2-level shallow path."""
    verify_workdisk_volume_uuid(root)
    valid_id = validate_node_id(node_id)
    if domain not in WIKI_DOMAINS:
        raise ValueError(f"invalid_wiki_domain:{domain}")

    parent_dir = root / domain
    if subdir:
        safe_sub = _safe_filename(subdir)
        if "/" in subdir or "\\" in subdir:
            raise ValueError(f"wiki_max_depth_exceeded:{domain}/{subdir}")
        parent_dir = parent_dir / safe_sub
    parent_dir.mkdir(parents=True, exist_ok=True)

    stem = _safe_filename(filename or valid_id)
    file_path = parent_dir / f"{stem}.md"
    depth = check_shallow_depth(root, file_path)
    if depth > 2:
        raise ValueError(f"wiki_max_depth_exceeded:depth={depth}")

    now_iso = utc_now_iso()
    today = as_of or utc_today_str()
    meta: dict[str, Any] = {
        "id": valid_id,
        "title": title.strip(),
        "domain": domain,
        "node_type": node_type,
        "sw1": sw1.strip(),
        "sw2": sw2.strip(),
        "themes": list(dict.fromkeys(t.strip() for t in (themes or []) if t.strip())),
        "entities": list(dict.fromkeys(e.strip() for e in (entities or []) if e.strip())),
        "aliases": list(dict.fromkeys(a.strip() for a in (aliases or []) if a.strip())),
        "active_era": era_id,
        "status": "active",
        "created_at": now_iso,
        "updated_at": now_iso,
        "last_reviewed_at": today,
        "applied_atoms": [],
    }
    body = _render_dual_zone_body(
        title=title.strip(),
        active_thesis=active_thesis,
        era_id=era_id,
        era_start=today,
        era_driver=era_driver,
        valuation_anchor=valuation_anchor,
        invalidation_rule=invalidation_rule,
        links=links,
    )
    file_path.write_text(dump_frontmatter(meta) + "\n" + body, encoding="utf-8")
    if rebuild_index:
        _refresh_root_index_md(root)
        rebuild_wiki_index(root)
    log.info("research_wiki_node_created", node_id=valid_id, domain=domain, path=str(file_path))
    return file_path


def reclassify_wiki_node(
    root: Path,
    node_id: str,
    *,
    sw1: str | None = None,
    sw2: str | None = None,
    themes: list[str] | None = None,
    entities: list[str] | None = None,
    rebuild_index: bool = True,
) -> dict[str, Any]:
    """Reclassify a node purely by editing YAML frontmatter — zero path moves, zero broken links."""
    verify_workdisk_volume_uuid(root)
    path = _locate_node_file(root, node_id)
    text = path.read_text(encoding="utf-8")
    meta, body = split_frontmatter(text)
    before = {
        "sw1": meta.get("sw1", ""),
        "sw2": meta.get("sw2", ""),
        "themes": list(meta.get("themes") or []),
        "entities": list(meta.get("entities") or []),
    }
    if sw1 is not None:
        meta["sw1"] = sw1.strip()
    if sw2 is not None:
        meta["sw2"] = sw2.strip()
    if themes is not None:
        meta["themes"] = list(dict.fromkeys(t.strip() for t in themes if t.strip()))
    if entities is not None:
        meta["entities"] = list(dict.fromkeys(e.strip() for e in entities if e.strip()))
    meta["updated_at"] = utc_now_iso()
    path.write_text(dump_frontmatter(meta) + body, encoding="utf-8")

    _append_dispatch_log(
        root,
        "reclassify_yaml",
        f"`{node_id}` sw1={meta.get('sw1')} sw2={meta.get('sw2')} themes={meta.get('themes')}",
    )
    index_stats = rebuild_wiki_index(root) if rebuild_index else None
    log.info(
        "research_wiki_node_reclassified", node_id=node_id, sw1=meta.get("sw1"), sw2=meta.get("sw2")
    )
    return {
        "node_id": node_id,
        "path": str(path),
        "before": before,
        "after": {
            "sw1": meta.get("sw1", ""),
            "sw2": meta.get("sw2", ""),
            "themes": meta.get("themes", []),
            "entities": meta.get("entities", []),
        },
        "index_stats": index_stats,
    }


def submit_intake_atom(root: Path, atom: AtomicIntelCard) -> dict[str, Any]:
    """Record an atomic intelligence card into 00-intake/daily-briefs/YYYY-MM-DD.md (idempotent)."""
    verify_workdisk_volume_uuid(root)
    atom_id = atom.resolved_atom_id()
    brief_date = atom.event_date.strip() or utc_today_str()
    brief_dir = root / "00-intake" / "daily-briefs"
    brief_dir.mkdir(parents=True, exist_ok=True)
    brief_path = brief_dir / f"{brief_date}.md"

    if brief_path.is_file():
        existing = brief_path.read_text(encoding="utf-8")
        if f"`{atom_id}`" in existing:
            return {
                "atom_id": atom_id,
                "brief_path": str(brief_path),
                "duplicate": True,
            }
    else:
        existing = f"# Daily Intake Brief ({brief_date})\n\n"

    tier_badge = (
        "[可引精确数值]" if allows_exact_numbers(atom.source_tier) else "[仅机制与观点·非财务定数]"
    )
    entry = (
        f"## `{atom_id}` {atom.title or atom.claim[:48]}\n"
        f"- **来源**: `{atom.source_id}` | **信源分级**: `{atom.source_tier}` {tier_badge}\n"
        f"- **路由建议**: `{atom.suggested_route}` | **分类**: sw1=`{atom.sw1}` sw2=`{atom.sw2}`\n"
        f"- **核心陈述**: {atom.claim.strip()}\n"
        + (f"- **证据摘录**: {atom.evidence.strip()}\n" if atom.evidence.strip() else "")
        + "\n"
    )
    brief_path.write_text(existing.rstrip() + "\n\n" + entry, encoding="utf-8")
    _append_dispatch_log(
        root,
        "intake_atom",
        f"`{atom_id}` ({atom.source_tier}) -> daily-briefs/{brief_date}.md",
    )
    return {
        "atom_id": atom_id,
        "brief_path": str(brief_path),
        "duplicate": False,
    }


def _next_era_id(current_era: str) -> str:
    match = _ERA_NUM_RE.match(current_era.strip())
    if not match:
        return "Era-2"
    return f"Era-{int(match.group(1)) + 1}"


def _write_regime_shift_snapshot(
    root: Path,
    *,
    node_id: str,
    old_meta: dict[str, Any],
    old_body: str,
    old_era: str,
    new_era: str,
    shift_date: str,
    shift_trigger: str,
    atom_id: str,
) -> tuple[str, Path]:
    """Automatically persist an immutable dated Snapshot when Regime_Shift occurs."""
    snap_dir = root / "00-intake" / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    safe_date = re.sub(r"[^0-9]", "", shift_date) or re.sub(r"[^0-9]", "", utc_today_str())
    era_slug = old_era.lower().replace("-", "_")
    snap_id = f"snap_{node_id}_{safe_date}_{era_slug}"
    if len(snap_id) > 64:
        snap_id = f"snap_{node_id[:28]}_{safe_date}_{era_slug[:10]}"
    snap_path = snap_dir / f"{snap_id}.md"

    snap_meta: dict[str, Any] = {
        "id": snap_id,
        "title": f"Snapshot: {old_meta.get('title', node_id)} ({old_era} -> {new_era})",
        "domain": "00-intake",
        "node_type": "snapshot",
        "snapshot_of": node_id,
        "previous_era": old_era,
        "next_era": new_era,
        "shift_date": shift_date,
        "shift_trigger": shift_trigger,
        "trigger_atom_id": atom_id,
        "sw1": old_meta.get("sw1", ""),
        "sw2": old_meta.get("sw2", ""),
        "themes": list(old_meta.get("themes") or []),
        "entities": list(old_meta.get("entities") or []),
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    snap_body = (
        f"# Regime Shift Snapshot: {old_meta.get('title', node_id)}\n\n"
        f"- **原节点**: {format_wikilink(node_id, str(old_meta.get('title', node_id)))}\n"
        f"- **范式切换**: `{old_era}` -> `{new_era}`（日期：`{shift_date}`）\n"
        f"- **触发信号**: {shift_trigger}\n"
        f"- **触发原子 ID**: `{atom_id}`\n\n"
        "---\n\n"
        "## 冻结前全文备份\n\n"
        f"{old_body.strip()}\n"
    )
    snap_path.write_text(dump_frontmatter(snap_meta) + "\n" + snap_body, encoding="utf-8")
    return snap_id, snap_path


def _increment_evidence_count(body: str) -> str:
    pattern = re.compile(r"(-\s*\*\*强化证据计数\*\*:\s*`)(\d+)(`)")
    match = pattern.search(body)
    if not match:
        return body
    new_val = int(match.group(2)) + 1
    return pattern.sub(rf"\g<1>{new_val}\g<3>", body, count=1)


def _insert_before_marker(body: str, marker: str, insertion: str) -> str:
    idx = body.find(marker)
    if idx == -1:
        return body.rstrip() + "\n\n" + insertion.strip() + "\n"
    return body[:idx].rstrip() + "\n" + insertion.strip() + "\n\n" + body[idx:]


def apply_one_hop_update(
    root: Path,
    atom: AtomicIntelCard,
    target_node_ids: list[str],
    *,
    route: ChangeRoute | None = None,
    new_thesis: str | None = None,
    shift_trigger: str | None = None,
    valuation_anchor: str | None = None,
    invalidation_rule: str | None = None,
    pit_outcome: str | None = None,
    max_targets: int = 2,
    hop_depth: int = 0,
    rebuild_index: bool = True,
) -> ThesisUpdateResult:
    """Apply an atomic intel card strictly 1-Hop to 1-2 direct leaf nodes with atom_id idempotency.

    Anti-avalanche guarantees:
    1. Rejects any cascaded call with hop_depth > 0 (`one_hop_cascade_forbidden`).
    2. Caps direct write fan-out to `max_targets` (default 2) leaf pages.
    3. Never traverses or mutates outgoing [[wikilink]] neighbors.
    4. Enforces `atom_id` idempotency lock across both page frontmatter and SQLite index.
    """
    verify_workdisk_volume_uuid(root)
    if hop_depth > 0:
        raise ValueError("one_hop_cascade_forbidden: recursive multi-hop writes are prohibited")

    resolved_route: ChangeRoute = route or atom.suggested_route
    if resolved_route not in VALID_CHANGE_ROUTES:
        raise ValueError(f"invalid_change_route:{resolved_route}")

    dedup_targets = list(dict.fromkeys(validate_node_id(nid) for nid in target_node_ids))
    if not dedup_targets:
        raise ValueError("one_hop_targets_empty")
    if len(dedup_targets) > max_targets:
        raise ValueError(
            f"one_hop_target_limit_exceeded:requested={len(dedup_targets)},max={max_targets}"
        )

    atom_id = atom.resolved_atom_id()
    event_date = atom.event_date.strip() or utc_today_str()
    now_iso = utc_now_iso()
    db_path = root / DEFAULT_INDEX_FILENAME
    tier_note = "" if allows_exact_numbers(atom.source_tier) else " [仅机制与观点·非财务定数]"

    node_registry = _find_all_node_files(root)

    # Atomic pre-validation: verify ALL targets exist and are leaf-writable before ANY write
    validated_targets: list[tuple[str, Path, dict[str, Any], str]] = []
    for node_id in dedup_targets:
        if node_id not in node_registry:
            raise FileNotFoundError(f"wiki_target_node_not_found:{node_id}")
        page_path = node_registry[node_id]
        raw_text = page_path.read_text(encoding="utf-8")
        meta, body = split_frontmatter(raw_text)
        node_type = str(meta.get("node_type") or "")
        if node_type and node_type not in LEAF_WRITABLE_TYPES:
            raise ValueError(f"one_hop_non_writable_node_type:{node_id}:{node_type}")
        validated_targets.append((node_id, page_path, meta, body))

    submit_intake_atom(root, atom)

    touched: list[str] = []
    skipped: list[str] = []
    snapshots: list[str] = []
    new_eras: dict[str, str] = {}

    for node_id, page_path, meta, body in validated_targets:

        applied_list = list(meta.get("applied_atoms") or [])
        if atom_id in applied_list or is_atom_applied(db_path, atom_id, node_id):
            skipped.append(node_id)
            continue

        old_era = str(meta.get("active_era") or "Era-1")
        ledger_entry = (
            f"  - `{event_date}` [{resolved_route}] (`{atom_id}`, `{atom.source_tier}`{tier_note}) "
            f"{atom.claim.strip()}"
        )
        if atom.evidence.strip():
            ledger_entry += f" — 证据：{atom.evidence.strip()}"

        if resolved_route == "Reinforce":
            body = _increment_evidence_count(body)
            body = body.rstrip() + "\n" + ledger_entry + "\n"
        elif resolved_route == "Marginal_Delta":
            delta_line = (
                f"- `{event_date}` (`{atom_id}`, `{atom.source_tier}`{tier_note}): "
                f"{atom.claim.strip()}"
            )
            body = body.replace("- （暂无新增边际分歧）\n", "")
            if "### 关联节点" in body:
                body = _insert_before_marker(body, "### 关联节点", delta_line)
            else:
                body = _insert_before_marker(body, DAG_ROLLUP_START, delta_line)
            body = body.rstrip() + "\n" + ledger_entry + "\n"
        elif resolved_route == "Regime_Shift":
            next_era = _next_era_id(old_era)
            trigger_text = (shift_trigger or atom.claim).strip()
            snap_id, snap_path = _write_regime_shift_snapshot(
                root,
                node_id=node_id,
                old_meta=meta,
                old_body=body,
                old_era=old_era,
                new_era=next_era,
                shift_date=event_date,
                shift_trigger=trigger_text,
                atom_id=atom_id,
            )
            snapshots.append(str(snap_path))
            new_eras[node_id] = next_era

            # Freeze previous Era header status and append shift block
            body = body.replace(
                f"### {old_era}（",
                f"### {old_era}（frozen {event_date} | ",
                1,
            ).replace("status: ACTIVE）", f"status: FROZEN -> {next_era}）", 1)

            # Update upper active thesis lines
            body = re.sub(
                r"(-\s*\*\*当前范式 \(`active_era`\)\*\*:\s*`)[^`]+(`（起始：)[^）]+(）)",
                rf"\g<1>{next_era}\g<2>{event_date}\g<3>",
                body,
                count=1,
            )
            if new_thesis:
                body = re.sub(
                    r"(-\s*\*\*核心活逻辑\*\*:\s*).*",
                    rf"\g<1>{new_thesis.strip()}",
                    body,
                    count=1,
                )
            if valuation_anchor:
                body = re.sub(
                    r"(-\s*\*\*估值与定价锚\*\*:\s*).*",
                    rf"\g<1>{valuation_anchor.strip()}",
                    body,
                    count=1,
                )
            if invalidation_rule:
                body = re.sub(
                    r"(-\s*\*\*失效底线\*\*:\s*).*",
                    rf"\g<1>{invalidation_rule.strip()}",
                    body,
                    count=1,
                )

            snap_link = format_wikilink(snap_id, f"{old_era} 快照 {event_date}")
            new_era_card = (
                f"\n  - `{event_date}` [Regime_Shift] 冻结 `{old_era}`，已自动归档快照 {snap_link}。\n\n"
                f"### {next_era}（{event_date} ~ Present | status: ACTIVE）\n"
                f"- **切换触发**: {trigger_text}\n"
                f"- **新核心驱动**: {(new_thesis or atom.claim).strip()}\n"
                f"- **估值锚**: {(valuation_anchor or '沿用/待重估').strip()}\n"
                f"- **失效条件**: {(invalidation_rule or '待补充').strip()}\n"
                f"- **历史快照**: {snap_link}\n"
                "- **演变记录**:\n"
                f"{ledger_entry}\n"
            )
            body = body.rstrip() + new_era_card
            meta["active_era"] = next_era
            meta["status"] = "active"
        elif resolved_route == "Falsified":
            meta["status"] = "falsified"
            pit_note = f" | PIT 验证结果: {pit_outcome.strip()}" if pit_outcome else ""
            body = body.replace("status: ACTIVE）", f"status: FALSIFIED {event_date}）", 1)
            falsified_banner = (
                f"- **证伪告警 (`FALSIFIED`)**: `{event_date}` (`{atom_id}`) "
                f"{atom.claim.strip()}{pit_note}"
            )
            body = _insert_before_marker(body, "### 最新边际变化与核心分歧", falsified_banner)
            body = body.rstrip() + "\n" + ledger_entry + pit_note + "\n"

        applied_list.append(atom_id)
        meta["applied_atoms"] = applied_list
        meta["updated_at"] = now_iso
        meta["last_reviewed_at"] = event_date

        page_path.write_text(dump_frontmatter(meta) + body, encoding="utf-8")
        record_applied_atom(
            db_path,
            atom_id=atom_id,
            node_id=node_id,
            source_id=atom.source_id,
            source_tier=atom.source_tier,
            route=resolved_route,
            applied_at=now_iso,
        )
        touched.append(node_id)
        _append_dispatch_log(
            root,
            f"one_hop_{resolved_route}",
            f"`{atom_id}` -> `{node_id}` (hop=1, era={meta.get('active_era')})",
        )

    if rebuild_index and touched:
        rebuild_wiki_index(root)

    log.info(
        "research_wiki_one_hop_applied",
        atom_id=atom_id,
        route=resolved_route,
        touched=len(touched),
        skipped=len(skipped),
        snapshots=len(snapshots),
    )
    return ThesisUpdateResult(
        atom_id=atom_id,
        route=resolved_route,
        hop_count=1 if touched else 0,
        touched_nodes=tuple(touched),
        skipped_idempotent=tuple(skipped),
        snapshot_paths=tuple(snapshots),
        new_eras=new_eras,
    )


def _extract_active_thesis_line(body: str) -> str:
    match = re.search(r"-\s*\*\*核心活逻辑\*\*:\s*(.+)", body)
    return match.group(1).strip() if match else ""


def run_weekly_dag_rollup(
    root: Path,
    *,
    as_of: str | None = None,
    custom_edges: list[tuple[str, str]] | None = None,
    rebuild_index: bool = True,
) -> RollupSummary:
    """Weekly strictly bottom-up unidirectional DAG rollup: company -> sw2 -> sw1 -> theme/strategy.

    Raises ValueError if any edge violates strict bottom-up ordering or introduces a cycle.
    """
    verify_workdisk_volume_uuid(root)
    rollup_date = as_of or utc_today_str()
    registry = _find_all_node_files(root)

    metas: dict[str, dict[str, Any]] = {}
    bodies: dict[str, str] = {}
    for nid, path in registry.items():
        meta, body = split_frontmatter(path.read_text(encoding="utf-8"))
        metas[nid] = meta
        bodies[nid] = body

    # Collect bottom-up directed edges (child -> parent)
    edges: set[tuple[str, str]] = set()
    for nid, meta in metas.items():
        ntype = str(meta.get("node_type") or "")
        if ntype not in DAG_ROLLUP_LEVEL:
            continue
        child_lvl = DAG_ROLLUP_LEVEL[ntype]
        # company -> sw2 or sw1; sw2 -> sw1; sw1 -> theme
        sw2_ref = str(meta.get("sw2") or "").strip()
        sw1_ref = str(meta.get("sw1") or "").strip()
        sw1_id = SW1_NAME_TO_ID.get(sw1_ref, sw1_ref)

        if child_lvl == 0:  # company
            if (
                sw2_ref in metas
                and DAG_ROLLUP_LEVEL.get(str(metas[sw2_ref].get("node_type")), -1) == 1
            ):
                edges.add((nid, sw2_ref))
            elif (
                sw1_id in metas
                and DAG_ROLLUP_LEVEL.get(str(metas[sw1_id].get("node_type")), -1) == 2
            ):
                edges.add((nid, sw1_id))
        elif (
            child_lvl == 1
            and sw1_id in metas
            and DAG_ROLLUP_LEVEL.get(str(metas[sw1_id].get("node_type")), -1) == 2
        ):
            edges.add((nid, sw1_id))

        # Any lower level (company / sw2 / sw1) can roll up into declared themes (level 3)
        if child_lvl < 3:
            for theme_id in meta.get("themes") or []:
                t_id = str(theme_id).strip()
                if (
                    t_id in metas
                    and DAG_ROLLUP_LEVEL.get(str(metas[t_id].get("node_type")), -1) == 3
                ):
                    edges.add((nid, t_id))

    if custom_edges:
        for src, dst in custom_edges:
            edges.add((src, dst))

    # Validate strict upward level monotonicity AND Kahn topological acyclicity
    adj: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = defaultdict(int)
    nodes_in_dag: set[str] = set()
    for src, dst in edges:
        if src not in metas or dst not in metas:
            raise FileNotFoundError(f"dag_edge_node_missing:{src}->{dst}")
        src_lvl = DAG_ROLLUP_LEVEL.get(str(metas[src].get("node_type")), -1)
        dst_lvl = DAG_ROLLUP_LEVEL.get(str(metas[dst].get("node_type")), -1)
        if src == dst or src_lvl < 0 or dst_lvl < 0 or dst_lvl <= src_lvl:
            raise ValueError(
                f"wiki_dag_non_unidirectional_edge:{src}(L{src_lvl})->{dst}(L{dst_lvl})"
            )
        adj[src].append(dst)
        indeg[dst] += 1
        nodes_in_dag.add(src)
        nodes_in_dag.add(dst)

    queue: deque[str] = deque(sorted(n for n in nodes_in_dag if indeg[n] == 0))
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    if visited != len(nodes_in_dag):
        raise ValueError("wiki_dag_cycle_detected")

    # Group incoming children per parent and process strictly level 1 -> 2 -> 3
    children_of: dict[str, list[str]] = defaultdict(list)
    for src, dst in sorted(edges):
        children_of[dst].append(src)

    updated_nodes: list[str] = []
    levels_processed: list[int] = []
    for level in (1, 2, 3):
        level_parents = sorted(
            pid
            for pid in children_of
            if DAG_ROLLUP_LEVEL.get(str(metas[pid].get("node_type")), -1) == level
        )
        if not level_parents:
            continue
        levels_processed.append(level)
        for pid in level_parents:
            kids = children_of[pid]
            summary_lines = [
                DAG_ROLLUP_START,
                f"### 周度自下而上汇总（DAG Rollup · {rollup_date}）",
            ]
            for cid in kids:
                cmeta = metas[cid]
                ctitle = str(cmeta.get("title") or cid)
                cera = str(cmeta.get("active_era") or "Era-1")
                cstatus = str(cmeta.get("status") or "active")
                cthesis = _extract_active_thesis_line(bodies[cid])[:120]
                summary_lines.append(
                    f"- {format_wikilink(cid, ctitle)} [`{cera}` · `{cstatus}`]: {cthesis}"
                )
            summary_lines.append(DAG_ROLLUP_END)
            block = "\n".join(summary_lines)

            pbody = bodies[pid]
            if DAG_ROLLUP_START in pbody and DAG_ROLLUP_END in pbody:
                pattern = re.compile(
                    re.escape(DAG_ROLLUP_START) + r".*?" + re.escape(DAG_ROLLUP_END),
                    re.DOTALL,
                )
                pbody = pattern.sub(block, pbody, count=1)
            else:
                pbody = _insert_before_marker(pbody, EVOLUTION_LEDGER_HEADER, block)

            metas[pid]["updated_at"] = utc_now_iso()
            bodies[pid] = pbody
            registry[pid].write_text(dump_frontmatter(metas[pid]) + pbody, encoding="utf-8")
            updated_nodes.append(pid)

    _append_dispatch_log(
        root,
        "weekly_dag_rollup",
        f"as_of={rollup_date} levels={levels_processed} updated={len(updated_nodes)} edges={len(edges)}",
    )
    if rebuild_index and updated_nodes:
        rebuild_wiki_index(root)

    log.info(
        "research_wiki_weekly_dag_completed",
        as_of=rollup_date,
        updated=len(updated_nodes),
        edges=len(edges),
    )
    return RollupSummary(
        as_of=rollup_date,
        levels_processed=tuple(levels_processed),
        updated_nodes=tuple(updated_nodes),
        edges_traversed=len(edges),
    )


def audit_research_wiki(root: Path, *, stale_days: int = 90) -> GraphAuditReport:
    """Read-only integrity audit across all 7 shallow domains using stable node_ids."""
    node_paths: dict[str, list[Path]] = defaultdict(list)
    node_metas: dict[str, dict[str, Any]] = {}
    node_bodies: dict[str, str] = {}
    depth_violations: list[str] = []
    missing_dual_zone: list[str] = []
    stale_eras: list[str] = []

    cutoff = datetime.now(UTC) - timedelta(days=stale_days)

    for domain in WIKI_DOMAINS:
        domain_dir = root / domain
        if not domain_dir.is_dir():
            continue
        if domain == "00-intake":
            md_files = [
                p
                for sub in ("sources", "snapshots")
                for p in sorted((domain_dir / sub).glob("*.md"))
            ]
        else:
            md_files = sorted(domain_dir.rglob("*.md"))

        for md in md_files:
            rel = md.relative_to(root).as_posix()
            depth = check_shallow_depth(root, md)
            if depth > 2:
                depth_violations.append(f"{rel} (depth={depth})")
            text = md.read_text(encoding="utf-8", errors="replace")
            meta, body = split_frontmatter(text)
            nid = str(meta.get("id") or "").strip()
            if not nid:
                continue
            node_paths[nid].append(md)
            node_metas[nid] = meta
            node_bodies[nid] = body

            if domain != "00-intake":
                if ACTIVE_THESIS_HEADER not in body or EVOLUTION_LEDGER_HEADER not in body:
                    missing_dual_zone.append(nid)
                reviewed = str(meta.get("last_reviewed_at") or "").strip()
                if reviewed:
                    try:
                        dt = datetime.strptime(reviewed[:10], "%Y-%m-%d").replace(tzinfo=UTC)
                        if dt < cutoff:
                            stale_eras.append(f"{nid} (last_reviewed={reviewed[:10]})")
                    except ValueError:
                        pass

    duplicates = sorted(
        f"{nid}: {[p.relative_to(root).as_posix() for p in paths]}"
        for nid, paths in node_paths.items()
        if len(paths) > 1
    )

    inbound: dict[str, int] = {
        nid: 0 for nid, meta in node_metas.items() if meta.get("domain") != "00-intake"
    }
    index_text = (
        (root / "index.md").read_text(encoding="utf-8") if (root / "index.md").is_file() else ""
    )
    for dst_id, _lbl in extract_wikilinks(index_text):
        if dst_id in inbound:
            inbound[dst_id] += 1

    dangling: list[str] = []
    edge_count = 0
    for nid, body in node_bodies.items():
        for dst_id, _lbl in extract_wikilinks(body):
            edge_count += 1
            if dst_id not in node_metas:
                dangling.append(f"{nid} -> [[{dst_id}]]")
            elif dst_id != nid and dst_id in inbound:
                inbound[dst_id] += 1

    orphans = sorted(nid for nid, cnt in inbound.items() if cnt == 0)
    passed = not (duplicates or dangling or depth_violations or missing_dual_zone)
    log.info(
        "research_wiki_v2_audited",
        passed=passed,
        nodes=len(node_metas),
        edges=edge_count,
        dangling=len(dangling),
        orphans=len(orphans),
        stale=len(stale_eras),
    )
    return GraphAuditReport(
        passed=passed,
        node_count=len(node_metas),
        edge_count=edge_count,
        dangling_links=dangling,
        orphan_nodes=orphans,
        duplicate_node_ids=duplicates,
        depth_violations=depth_violations,
        missing_dual_zone=missing_dual_zone,
        stale_eras=stale_eras,
    )
