"""Schema DDL, temp views, builtin theme defaults, starter payloads, and codec helpers."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from typing import Any

_FACADE_MODULE_NAME = "app.research_web.logic.storage"
_COMPLIANCE_FIELDS = ("compliance_block", "compliance_reason", "allow_add_on_dip")


def _facade() -> Any:
    """Return the logic.storage facade module so monkeypatching always works."""
    return sys.modules[_FACADE_MODULE_NAME]


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def make_entity_id(symbol: str) -> str:
    digest = hashlib.sha256(symbol.upper().encode("utf-8")).hexdigest()[:24]
    return f"ent_{digest}"


_TEMP_VIEWS_SQL = """
            CREATE TEMP VIEW protected_claims AS
                SELECT * FROM logic_claims WHERE id GLOB 'asset_*'
                OR CASE WHEN json_valid(metrics_snapshot_json)
                    THEN json_type(metrics_snapshot_json, '$._promotion') IS NOT NULL
                    ELSE 1 END;
            CREATE TEMP VIEW legacy_promotions AS
                SELECT * FROM protected_claims WHERE CASE WHEN json_valid(metrics_snapshot_json)
                    THEN json_extract(metrics_snapshot_json, '$._promotion.account') IS NULL
                    ELSE 1 END;
            -- Legacy group decisions copied the same private resolution to every peer.
            CREATE TEMP VIEW ordinary_claims AS
                SELECT c.id, target_kind, target_id, theme_node_id, claim_kind, evidence_tier,
                    stance, title, body, verify_metric, verify_deadline, status, status_reason,
                    metrics_snapshot_json, source_id, source_label, source_date, intake_batch_id,
                    mixed.gid IS NOT NULL AS mixed_group,
                    CASE WHEN mixed.gid IS NULL THEN conflict_group_id END AS conflict_group_id,
                    CASE WHEN mixed.gid IS NULL THEN conflict_resolved ELSE 0 END AS conflict_resolved,
                    CASE WHEN mixed.gid IS NULL THEN resolution_note ELSE '' END AS resolution_note,
                    created_at, updated_at
                FROM logic_claims c LEFT JOIN (
                    SELECT DISTINCT conflict_group_id AS gid FROM protected_claims
                    WHERE conflict_group_id IS NOT NULL
                ) mixed ON c.conflict_group_id = mixed.gid
                WHERE c.id NOT IN (SELECT id FROM protected_claims);
            CREATE TEMP VIEW protected_sources AS
                SELECT source_id AS id FROM protected_claims WHERE source_id IS NOT NULL
                UNION SELECT source_id FROM logic_journal_links WHERE source_id IS NOT NULL
                    AND (claim_id GLOB 'asset_*' OR claim_id IN (SELECT id FROM protected_claims))
                UNION SELECT id FROM logic_source_credits WHERE name IN
                    (SELECT source_label FROM legacy_promotions WHERE source_label != '');
            CREATE TEMP VIEW ordinary_links AS
                SELECT * FROM logic_journal_links WHERE
                (claim_id IS NULL OR (claim_id NOT GLOB 'asset_*' AND claim_id NOT IN (SELECT id FROM protected_claims)))
                AND (source_id IS NULL OR (source_id NOT GLOB 'asset_*' AND source_id NOT IN (SELECT id FROM protected_sources)));
        """


_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS logic_themes (
        slug                TEXT PRIMARY KEY,
        name                TEXT NOT NULL,
        domain              TEXT NOT NULL,
        origin              TEXT NOT NULL DEFAULT 'custom',
        question            TEXT NOT NULL DEFAULT '',
        beta_stage          TEXT NOT NULL DEFAULT 'watch',
        beta_note           TEXT NOT NULL DEFAULT '',
        pricing_power_stage TEXT NOT NULL DEFAULT 'unknown',
        valuation_anchor    TEXT NOT NULL DEFAULT '',
        forbidden_anchor    TEXT NOT NULL DEFAULT '',
        global_anchors_json TEXT NOT NULL DEFAULT '[]',
        sw1_industries_json TEXT NOT NULL DEFAULT '[]',
        chain_json          TEXT NOT NULL DEFAULT '[]',
        nodes_json          TEXT NOT NULL DEFAULT '[]',
        archived            INTEGER NOT NULL DEFAULT 0,
        revision            INTEGER NOT NULL DEFAULT 1,
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS logic_entities (
        id                       TEXT PRIMARY KEY,
        symbol                   TEXT NOT NULL UNIQUE,
        name                     TEXT NOT NULL,
        primary_theme_slug       TEXT REFERENCES logic_themes(slug) ON DELETE SET NULL,
        secondary_themes_json    TEXT NOT NULL DEFAULT '[]',
        lifecycle_stage          TEXT NOT NULL DEFAULT 'tracking',
        verdict_tier             TEXT NOT NULL DEFAULT 'unrated',
        business_purity_json     TEXT NOT NULL DEFAULT '[]',
        beta_alpha_rule_json     TEXT NOT NULL DEFAULT '{}',
        forensic_layer2_json     TEXT NOT NULL DEFAULT '{}',
        red_team_questions_json  TEXT NOT NULL DEFAULT '[]',
        watchlist_rules_json     TEXT NOT NULL DEFAULT '{}',
        seven_dim_overrides_json TEXT NOT NULL DEFAULT '{}',
        legacy_dossier_id        TEXT,
        archived                 INTEGER NOT NULL DEFAULT 0,
        revision                 INTEGER NOT NULL DEFAULT 1,
        created_at               TEXT NOT NULL,
        updated_at               TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logic_entities_theme ON logic_entities(primary_theme_slug)",
    "CREATE INDEX IF NOT EXISTS idx_logic_entities_stage ON logic_entities(lifecycle_stage)",
    """
    CREATE TABLE IF NOT EXISTS logic_claims (
        id                    TEXT PRIMARY KEY,
        target_kind           TEXT NOT NULL,
        target_id             TEXT NOT NULL,
        theme_node_id         TEXT,
        claim_kind            TEXT NOT NULL DEFAULT 'thesis',
        evidence_tier         TEXT NOT NULL DEFAULT 'L2',
        stance                TEXT NOT NULL DEFAULT 'neutral',
        title                 TEXT NOT NULL,
        body                  TEXT NOT NULL DEFAULT '',
        verify_metric         TEXT NOT NULL DEFAULT '',
        verify_deadline       TEXT,
        status                TEXT NOT NULL DEFAULT 'open',
        status_reason         TEXT NOT NULL DEFAULT '',
        metrics_snapshot_json TEXT NOT NULL DEFAULT '{}',
        source_id             TEXT,
        source_label          TEXT NOT NULL DEFAULT '',
        source_date           TEXT,
        intake_batch_id       TEXT,
        conflict_group_id     TEXT,
        conflict_resolved     INTEGER NOT NULL DEFAULT 0,
        resolution_note       TEXT NOT NULL DEFAULT '',
        created_at            TEXT NOT NULL,
        updated_at            TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logic_claims_target ON logic_claims(target_kind, target_id)",
    "CREATE INDEX IF NOT EXISTS idx_logic_claims_deadline ON logic_claims(verify_deadline, status)",
    "CREATE INDEX IF NOT EXISTS idx_logic_claims_conflict ON logic_claims(conflict_group_id, conflict_resolved)",
    """
    CREATE TABLE IF NOT EXISTS logic_intake_batches (
        id                      TEXT PRIMARY KEY,
        parent_batch_id         TEXT,
        title                   TEXT NOT NULL,
        input_type              TEXT NOT NULL,
        original_filename       TEXT NOT NULL DEFAULT '',
        content_sha256          TEXT NOT NULL,
        source_id               TEXT,
        source_label            TEXT NOT NULL DEFAULT '',
        evidence_tier           TEXT NOT NULL DEFAULT 'L2',
        doc_date                TEXT,
        target_theme_slug       TEXT,
        target_symbol           TEXT,
        raw_excerpt             TEXT NOT NULL DEFAULT '',
        parse_meta_json         TEXT NOT NULL DEFAULT '{}',
        separation_json         TEXT NOT NULL DEFAULT '{}',
        l0_crosscheck_json      TEXT NOT NULL DEFAULT '[]',
        version_diff_json       TEXT NOT NULL DEFAULT '{}',
        detected_conflicts_json TEXT NOT NULL DEFAULT '[]',
        proposed_items_json     TEXT NOT NULL DEFAULT '[]',
        review_status           TEXT NOT NULL DEFAULT 'pending',
        committed_refs_json     TEXT NOT NULL DEFAULT '{}',
        created_at              TEXT NOT NULL,
        updated_at              TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logic_intake_status ON logic_intake_batches(review_status, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_logic_intake_symbol ON logic_intake_batches(target_symbol, doc_date DESC)",
    """
    CREATE TABLE IF NOT EXISTS logic_source_credits (
        id                TEXT PRIMARY KEY,
        name              TEXT NOT NULL UNIQUE,
        source_type       TEXT NOT NULL DEFAULT 'sellside',
        default_tier      TEXT NOT NULL DEFAULT 'L2',
        total_intakes     INTEGER NOT NULL DEFAULT 0,
        l0_mismatch_count INTEGER NOT NULL DEFAULT 0,
        claims_supported  INTEGER NOT NULL DEFAULT 0,
        claims_refuted    INTEGER NOT NULL DEFAULT 0,
        avg_alpha_60d_pct REAL,
        notes             TEXT NOT NULL DEFAULT '',
        created_at        TEXT NOT NULL,
        updated_at        TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS logic_event_windows (
        id              TEXT PRIMARY KEY,
        title           TEXT NOT NULL,
        event_date      TEXT NOT NULL,
        theme_slug      TEXT REFERENCES logic_themes(slug) ON DELETE SET NULL,
        symbol          TEXT,
        severity        TEXT NOT NULL DEFAULT 'medium',
        category        TEXT NOT NULL DEFAULT 'catalyst',
        summary         TEXT NOT NULL DEFAULT '',
        source_batch_id TEXT,
        status          TEXT NOT NULL DEFAULT 'upcoming',
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logic_events_date ON logic_event_windows(event_date, status)",
    """
    CREATE TABLE IF NOT EXISTS logic_radar_snapshots (
        id           TEXT PRIMARY KEY,
        computed_at  TEXT NOT NULL,
        payload_json TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logic_radar_computed ON logic_radar_snapshots(computed_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS logic_journal_links (
        entry_id         TEXT PRIMARY KEY,
        symbol           TEXT NOT NULL,
        theme_slug       TEXT,
        entity_id        TEXT,
        claim_id         TEXT,
        source_id        TEXT,
        stock_return_pct REAL,
        sector_beta_pct  REAL,
        alpha_return_pct REAL,
        computed_at      TEXT,
        created_at       TEXT NOT NULL,
        updated_at       TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_logic_journal_links_symbol ON logic_journal_links(symbol)",
    "CREATE INDEX IF NOT EXISTS idx_logic_journal_links_entity ON logic_journal_links(entity_id)",
)


BUILTIN_THEME_DEFAULTS: dict[str, dict[str, Any]] = {
    "memory-chips-60": {
        "valuation_anchor": "PB历史分位 + 合约价二阶导",
        "forbidden_anchor": "禁用低PE抄底（周期顶部低PE陷阱）",
        "global_anchors": [
            {"symbol": "MU.US", "name": "美光科技", "market": "US", "role": "全球DRAM/HBM定价锚"},
            {"symbol": "WDC.US", "name": "西部数据", "market": "US", "role": "NAND周期景气锚"},
            {
                "symbol": "000660.KS",
                "name": "SK海力士",
                "market": "KR",
                "role": "HBM3E/HBM4核心龙头",
                "manual_only": True,
                "manual_trend": "unknown",
                "manual_note": "韩股暂未接通实时行情源，请手工跟踪业绩指引与股价趋势",
            },
        ],
        "sw1_industries": ["电子"],
    },
    "gold": {
        "valuation_anchor": "实际利率 + 央行购金斜率 + 美元信用",
        "forbidden_anchor": "禁用短期CPI单点线性外推",
        "global_anchors": [
            {
                "symbol": "GLD.US",
                "name": "SPDR黄金ETF",
                "market": "US",
                "role": "海外黄金配置资金锚",
            }
        ],
        "sw1_industries": ["有色金属"],
    },
    "gold-cycle": {
        "valuation_anchor": "债务周期 + 全球央行外汇储备占比",
        "forbidden_anchor": "禁用单一月度非农波动定大周期",
        "global_anchors": [
            {"symbol": "GLD.US", "name": "SPDR黄金ETF", "market": "US", "role": "黄金长周期锚"}
        ],
        "sw1_industries": ["有色金属"],
    },
    "dollar": {
        "valuation_anchor": "TGA + RRP + 美联储净流动性总量与价格",
        "forbidden_anchor": "禁用单一政策利率忽视财政管道",
        "global_anchors": [],
        "sw1_industries": ["非银金融", "银行"],
    },
    "ai-economy": {
        "valuation_anchor": "推理Token单价下降斜率 + 云厂CapEx ROI",
        "forbidden_anchor": "禁用无订单纯远期PS连乘估值",
        "global_anchors": [
            {"symbol": "NVDA.US", "name": "英伟达", "market": "US", "role": "全球AI算力总锚"},
            {"symbol": "AVGO.US", "name": "博通", "market": "US", "role": "ASIC与网络互联锚"},
        ],
        "sw1_industries": ["电子", "通信", "计算机"],
    },
    "inference-chips-42": {
        "valuation_anchor": "单Token推理能耗比 + 生态迁移成本",
        "forbidden_anchor": "禁用无生态量产假设的纸面算力对标",
        "global_anchors": [
            {"symbol": "NVDA.US", "name": "英伟达", "market": "US", "role": "推理算力生态锚"},
            {"symbol": "AVGO.US", "name": "博通", "market": "US", "role": "定制推理ASIC锚"},
        ],
        "sw1_industries": ["电子", "计算机"],
    },
    "model-hardware-chain": {
        "valuation_anchor": "头部云厂季度CapEx指引 + 光模块/服务器出货同比",
        "forbidden_anchor": "禁用单一概念映射忽略供应链份额验证",
        "global_anchors": [
            {"symbol": "NVDA.US", "name": "英伟达", "market": "US", "role": "硬件产业链需求总锚"}
        ],
        "sw1_industries": ["通信", "电子"],
    },
    "ainvest": {
        "valuation_anchor": "AI产业链各环节订单兑现与毛利率趋势",
        "forbidden_anchor": "禁用题材热度替代财报兑现",
        "global_anchors": [
            {"symbol": "NVDA.US", "name": "英伟达", "market": "US", "role": "AI产业链基准锚"}
        ],
        "sw1_industries": ["电子", "通信", "计算机"],
    },
    "bond-framework": {
        "valuation_anchor": "10Y/30Y国债期限利差 + DR007资金中枢",
        "forbidden_anchor": "禁用股市情绪替代债券供需与货币政策",
        "global_anchors": [],
        "sw1_industries": ["银行"],
    },
}


def starter_themes_payload(now_iso: str) -> list[dict[str, Any]]:
    return [
        {
            "slug": "semi-memory",
            "name": "半导体与存储周期",
            "domain": "industry",
            "origin": "seed_template",
            "question": "AI 驱动的 HBM/企业级存储景气是否能对冲消费级模组存货压力，当前处于周期哪一阶段？",
            "beta_stage": "resonance",
            "beta_note": "企业级 HBM 与高阶 eSSD 维持高景气，但消费级模组厂存货水位抬升需严密跟踪 2027-01 抛售窗口。",
            "pricing_power_stage": "institution_build",
            "valuation_anchor": "PB历史分位 + 合约价二阶导（DRAM/NAND 季度合约价斜率）",
            "forbidden_anchor": "禁用低PE抄底（强周期顶部低PE陷阱）",
            "global_anchors": [
                {
                    "symbol": "MU.US",
                    "name": "美光科技",
                    "market": "US",
                    "role": "全球DRAM/HBM核心定价锚",
                },
                {"symbol": "WDC.US", "name": "西部数据", "market": "US", "role": "NAND周期价格锚"},
                {
                    "symbol": "000660.KS",
                    "name": "SK海力士",
                    "market": "KR",
                    "role": "HBM绝对龙头",
                    "manual_only": True,
                    "manual_trend": "unknown",
                    "manual_note": "韩股未接入实时行情源，人工跟踪季度财报指引",
                },
            ],
            "sw1_industries": ["电子"],
            "chain": ["云厂CapEx", "HBM/企业级SSD", "晶圆厂稼动率", "模组库存水位", "合约价斜率"],
            "nodes": [
                {
                    "node_id": "n-mem-l1",
                    "parent_id": None,
                    "title": "L1：AI服务器拉动高阶存储结构性紧缺",
                    "level": "L1",
                    "thesis": "HBM 与大容量企业级 SSD 挤占标准 DRAM/NAND 先进制程产能。",
                    "stance": "bullish",
                    "status": "open",
                    "verify_deadline": "2027-03-31",
                    "updated_at": now_iso,
                },
                {
                    "node_id": "n-mem-l2-enterprise",
                    "parent_id": "n-mem-l1",
                    "title": "L2：企业级高端主控/封装真核心受益",
                    "level": "L2",
                    "thesis": "区分企业级高端存储与消费级低端模组，优先看毛利率稳定性与大厂认证。",
                    "stance": "bullish",
                    "status": "open",
                    "verify_deadline": "2027-01-31",
                    "updated_at": now_iso,
                },
                {
                    "node_id": "n-mem-l2-inventory",
                    "parent_id": "n-mem-l1",
                    "title": "L2：模组厂高库存去化与价格二阶导拐点",
                    "level": "L2",
                    "thesis": "警惕模组厂 800亿+ 存货在高点集中抛售引发现货与股价同步下杀。",
                    "stance": "bearish",
                    "status": "open",
                    "verify_deadline": "2027-01-31",
                    "updated_at": now_iso,
                },
            ],
        },
        {
            "slug": "humanoid-robot",
            "name": "人形机器人与具身智能",
            "domain": "industry",
            "origin": "seed_template",
            "question": "人形机器人从样机展示走向批量量产的关键硬件瓶颈与供应链真实份额花落谁家？",
            "beta_stage": "watch",
            "beta_note": "板块易受送样传闻与游资情绪驱动，须严格区分已获定点真核心与纯送样/减持瑕疵票。",
            "pricing_power_stage": "inst_hotmoney_resonance",
            "valuation_anchor": "真实定点单机价值量 × 可验证量产节奏（区分主业现金流底价与机器人期权）",
            "forbidden_anchor": "禁用百万台远期假设直接拍 50x PE 估值",
            "global_anchors": [
                {
                    "symbol": "TSLA.US",
                    "name": "特斯拉",
                    "market": "US",
                    "role": "Optimus量产节奏总锚",
                },
                {
                    "symbol": "NVDA.US",
                    "name": "英伟达",
                    "market": "US",
                    "role": "具身智能仿真与算力平台锚",
                },
            ],
            "sw1_industries": ["机械设备", "汽车", "电力设备"],
            "chain": ["大模型泛化", "灵巧手/丝杠/减速器", "头部主机厂定点", "降本良率", "批量交付"],
            "nodes": [
                {
                    "node_id": "n-bot-l1",
                    "parent_id": None,
                    "title": "L1：头部主机厂量产时间表与硬件定型",
                    "level": "L1",
                    "thesis": "跟踪 Optimus 及国内头部本体厂量产节点与 BOM 降本曲线。",
                    "stance": "bullish",
                    "status": "open",
                    "verify_deadline": "2027-06-30",
                    "updated_at": now_iso,
                },
                {
                    "node_id": "n-bot-l2-actuators",
                    "parent_id": "n-bot-l1",
                    "title": "L2：执行器/丝杠/减速器真定点 vs 题材映射分歧",
                    "level": "L2",
                    "thesis": "严防同行业卖方多空打架，优先采信 L0 订单/大股东增减持与真实量产良率。",
                    "stance": "neutral",
                    "status": "open",
                    "verify_deadline": "2027-03-31",
                    "updated_at": now_iso,
                },
            ],
        },
    ]
