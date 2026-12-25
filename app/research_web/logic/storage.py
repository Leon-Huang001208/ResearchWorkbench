"""Account-scoped SQLite WAL storage for Logic OS with RLock + flock and optimistic locking."""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # pragma: no cover - native Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

import errno
import hashlib
import json
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ..store import StoreError
from . import adjudication
from .discovery_claims import condition_guard
from .models import normalize_logic_symbol

log = get_logger(__name__)
_COMPLIANCE_FIELDS = ("compliance_block", "compliance_reason", "allow_add_on_dip")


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


class LogicStore:
    """Thread-safe, cross-process locked SQLite WAL store for Logic OS."""

    def __init__(self, root: Path, *, account=None) -> None:
        self._account = account
        self.root = Path(root)
        self.db_path = self.root / "logic.sqlite3"
        self.lock_path = self.root / ".logic.lock"
        self._rlock = threading.RLock()
        self._schema_ready = False

    def _ensure_dir(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    @contextmanager
    def _file_lock(self, *, exclusive: bool) -> Iterator[None]:
        self._ensure_dir()
        open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(self.lock_path), open_flags, 0o600)
        except OSError as exc:
            log.error("logic_lock_open_failed", error_type=type(exc).__name__)
            raise StoreError("逻辑库存储锁不可用", "logic_lock_unavailable", 503) from exc
        locked = False
        try:
            if fcntl is not None:
                mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                fcntl.flock(fd, mode)
                locked = True
            elif msvcrt is not None:
                deadline = time.monotonic() + 15.0
                while True:
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        locked = True
                        if os.fstat(fd).st_size == 0:
                            os.write(fd, b"0")
                        break
                    except OSError as exc:
                        if exc.errno == errno.EBADF:
                            raise StoreError("逻辑库锁异常", "logic_lock_unavailable", 503) from exc
                        if time.monotonic() >= deadline:
                            raise StoreError("逻辑库锁超时", "logic_lock_timeout", 503) from None
                        time.sleep(0.02)
            yield
        finally:
            try:
                if locked:
                    if fcntl is not None:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    elif msvcrt is not None:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            finally:
                os.close(fd)

    def _open_conn(self) -> sqlite3.Connection:
        self._ensure_dir()
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        # Connection-local views keep filters ahead of ordering, limits and aggregation.
        conn.executescript("""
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
        """)
        return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        for stmt in _DDL_STATEMENTS:
            conn.execute(stmt)
        self._schema_ready = True

    @contextmanager
    def read_conn(self) -> Iterator[sqlite3.Connection]:
        if not self._schema_ready or not self.db_path.is_file():
            with self.write_tx():
                pass
        with self._rlock, self._file_lock(exclusive=False):
            conn = self._open_conn()
            try:
                yield conn
            finally:
                conn.close()

    @contextmanager
    def write_tx(self) -> Iterator[sqlite3.Connection]:
        with self._rlock, self._file_lock(exclusive=True):
            conn = self._open_conn()
            try:
                if not self._schema_ready:
                    conn.execute("BEGIN IMMEDIATE")
                    self._init_schema(conn)
                    conn.execute("COMMIT")
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except StoreError:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            except sqlite3.IntegrityError as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                log.warning("logic_sqlite_integrity_error", error_type=type(exc).__name__)
                raise StoreError("记录已存在或外键约束不满足", "logic_conflict", 409) from exc
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                log.error("logic_sqlite_write_failed", error_type=type(exc).__name__)
                raise StoreError("逻辑库写入失败，请稍后重试", "logic_storage_error", 503) from exc
            finally:
                conn.close()

    # ---------- Bootstrap & Legacy Dossier Migration ----------

    def bootstrap(
        self,
        framework_items: list[dict[str, Any]],
        legacy_dossiers: list[dict[str, Any]],
    ) -> dict[str, int]:
        """Idempotently mount 11 builtin frameworks, seed 2 starter themes if fresh, and migrate dossiers."""
        now = utc_now_iso()
        mounted_fw = 0
        seeded_starters = 0
        migrated_dossiers = 0

        with self.write_tx() as conn:
            user_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])

            # 1. Non-destructively mount builtin frameworks
            for item in framework_items:
                slug = str(item.get("slug") or "").strip().lower()
                if not slug:
                    continue
                exists = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (slug,)
                ).fetchone()
                if exists:
                    continue
                defaults = BUILTIN_THEME_DEFAULTS.get(slug, {})
                chain = item.get("chain") or []
                if not chain and isinstance(item.get("sections"), list):
                    chain = [str(s.get("label") or s.get("id")) for s in item["sections"][:6]]
                conn.execute(
                    """
                    INSERT INTO logic_themes (
                        slug, name, domain, origin, question, beta_stage, beta_note,
                        pricing_power_stage, valuation_anchor, forbidden_anchor,
                        global_anchors_json, sw1_industries_json, chain_json, nodes_json,
                        archived, revision, created_at, updated_at
                    ) VALUES (?, ?, ?, 'builtin_embed', ?, 'watch', '', 'unknown', ?, ?, ?, ?, ?, '[]', 0, 1, ?, ?)
                    """,
                    (
                        slug,
                        str(item.get("name") or slug),
                        str(item.get("domain") or "industry"),
                        str(item.get("question") or ""),
                        str(defaults.get("valuation_anchor") or ""),
                        str(defaults.get("forbidden_anchor") or ""),
                        _dumps(defaults.get("global_anchors") or []),
                        _dumps(defaults.get("sw1_industries") or []),
                        _dumps(chain),
                        now,
                        now,
                    ),
                )
                mounted_fw += 1

            # 2. Seed 2 starter themes + 1 sample event window only when DB is freshly initialized
            if user_ver == 0:
                for st in starter_themes_payload(now):
                    exists = conn.execute(
                        "SELECT 1 FROM logic_themes WHERE slug = ?", (st["slug"],)
                    ).fetchone()
                    if exists:
                        continue
                    conn.execute(
                        """
                        INSERT INTO logic_themes (
                            slug, name, domain, origin, question, beta_stage, beta_note,
                            pricing_power_stage, valuation_anchor, forbidden_anchor,
                            global_anchors_json, sw1_industries_json, chain_json, nodes_json,
                            archived, revision, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
                        """,
                        (
                            st["slug"],
                            st["name"],
                            st["domain"],
                            st["origin"],
                            st["question"],
                            st["beta_stage"],
                            st["beta_note"],
                            st["pricing_power_stage"],
                            st["valuation_anchor"],
                            st["forbidden_anchor"],
                            _dumps(st["global_anchors"]),
                            _dumps(st["sw1_industries"]),
                            _dumps(st["chain"]),
                            _dumps(st["nodes"]),
                            now,
                            now,
                        ),
                    )
                    seeded_starters += 1
                # Sample hard event window for semi-memory
                ev_id = "evt_seed_memory_inventory_202701"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO logic_event_windows (
                        id, title, event_date, theme_slug, symbol, severity, category,
                        summary, source_batch_id, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, NULL, 'high', 'industry_supply', ?, NULL, 'upcoming', ?, ?)
                    """,
                    (
                        ev_id,
                        "存储模组厂800亿+存货抛售窗口",
                        "2027-01-31",
                        "semi-memory",
                        "跟踪消费级存储模组厂库存去化节奏与现货价格二阶导拐点，防止高库存集中抛压。",
                        now,
                        now,
                    ),
                )
                conn.execute("PRAGMA user_version = 1")

            # 3. Idempotent migration of legacy dossiers
            for dos in legacy_dossiers:
                legacy_id = str(dos.get("id") or "").strip()
                if not legacy_id:
                    continue
                already = conn.execute(
                    "SELECT id FROM logic_entities WHERE legacy_dossier_id = ?",
                    (legacy_id,),
                ).fetchone()
                if already is not None:
                    continue

                subject = dos.get("subject") if isinstance(dos.get("subject"), dict) else {}
                raw_sym = (
                    subject.get("key")
                    or subject.get("asset")
                    or subject.get("symbol")
                    or subject.get("code")
                    or ""
                )
                try:
                    sym = normalize_logic_symbol(str(raw_sym)) if raw_sym else ""
                except ValueError:
                    sym = ""
                if not sym:
                    sym = f"DOSSIER-{legacy_id[:12].upper()}"

                # Check if an entity with this symbol already exists
                existing_sym = conn.execute(
                    "SELECT id, legacy_dossier_id FROM logic_entities WHERE symbol = ?",
                    (sym,),
                ).fetchone()
                if existing_sym is not None:
                    ent_id = str(existing_sym["id"])
                    if not existing_sym["legacy_dossier_id"]:
                        conn.execute(
                            "UPDATE logic_entities SET legacy_dossier_id = ?, updated_at = ? WHERE id = ?",
                            (legacy_id, now, ent_id),
                        )
                else:
                    ent_id = make_entity_id(sym)
                    title = str(
                        subject.get("label") or dos.get("title") or subject.get("name") or sym
                    )
                    archived_flag = 1 if dos.get("archived") else 0
                    conn.execute(
                        """
                        INSERT INTO logic_entities (
                            id, symbol, name, primary_theme_slug, secondary_themes_json,
                            lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                            forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                            seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, NULL, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', ?, ?, 1, ?, ?)
                        """,
                        (ent_id, sym, title, legacy_id, archived_flag, now, now),
                    )
                migrated_dossiers += 1

                # Import dossier records into logic_claims idempotently
                for rec in dos.get("records") or []:
                    if not isinstance(rec, dict):
                        continue
                    rec_id = str(rec.get("id") or uuid4().hex[:16])
                    claim_id = f"leg_{legacy_id[:8]}_{rec_id[:16]}"
                    rec_kind = str(rec.get("kind") or "thesis")
                    mapped_kind = {
                        "opinion": "thesis",
                        "thesis": "thesis",
                        "assumption": "thesis",
                        "note": "thesis",
                        "catalyst": "catalyst",
                        "signal": "catalyst",
                        "risk": "risk",
                        "valuation": "valuation",
                        "milestone": "milestone",
                    }.get(rec_kind, "thesis")
                    rec_state = str(rec.get("state") or "open")
                    mapped_status = {
                        "open": "open",
                        "active": "open",
                        "supported": "supported",
                        "confirmed": "supported",
                        "refuted": "refuted",
                        "invalidated": "refuted",
                        "resolved": "dismissed",
                        "closed": "dismissed",
                        "dismissed": "dismissed",
                    }.get(rec_state, "open")
                    watch_until = rec.get("watch_until")
                    if isinstance(watch_until, str) and len(watch_until) >= 10:
                        watch_until = watch_until[:10]
                    else:
                        watch_until = None
                    rec_title = str(
                        rec.get("title") or rec.get("summary") or rec.get("text") or "历史档案记录"
                    )[:200]
                    rec_body = str(rec.get("body") or rec.get("text") or rec.get("note") or "")
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO logic_claims (
                            id, target_kind, target_id, theme_node_id, claim_kind, evidence_tier,
                            stance, title, body, verify_metric, verify_deadline, status, status_reason,
                            metrics_snapshot_json, source_id, source_label, source_date, intake_batch_id,
                            conflict_group_id, conflict_resolved, resolution_note, created_at, updated_at
                        ) VALUES (?, 'entity', ?, NULL, ?, 'L2', 'neutral', ?, ?, '', ?, ?, '', '{}', NULL, '历史档案迁移', NULL, NULL, NULL, 0, '', ?, ?)
                        """,
                        (
                            claim_id,
                            ent_id,
                            mapped_kind,
                            rec_title,
                            rec_body,
                            watch_until,
                            mapped_status,
                            str(rec.get("created_at") or now),
                            now,
                        ),
                    )

        return {
            "mounted_frameworks": mounted_fw,
            "seeded_starters": seeded_starters,
            "migrated_dossiers": migrated_dossiers,
        }

    # ---------- Row Serializers ----------

    @staticmethod
    def _serialize_theme(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "slug": row["slug"],
            "name": row["name"],
            "domain": row["domain"],
            "origin": row["origin"],
            "question": row["question"],
            "beta_stage": row["beta_stage"],
            "beta_note": row["beta_note"],
            "pricing_power_stage": row["pricing_power_stage"],
            "valuation_anchor": row["valuation_anchor"],
            "forbidden_anchor": row["forbidden_anchor"],
            "global_anchors": _loads(row["global_anchors_json"], []),
            "sw1_industries": _loads(row["sw1_industries_json"], []),
            "chain": _loads(row["chain_json"], []),
            "nodes": _loads(row["nodes_json"], []),
            "archived": bool(row["archived"]),
            "revision": int(row["revision"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _legacy_targets(conn):
        return {r[0] for r in conn.execute("SELECT target_id FROM legacy_promotions")}

    @staticmethod
    def _serialize_entity(row: sqlite3.Row, legacy_targets) -> dict[str, Any]:
        rule = _loads(row["beta_alpha_rule_json"], {})
        forensic = _loads(row["forensic_layer2_json"], {})
        if row["id"] in legacy_targets:
            # Older scans copied private text without any source provenance.
            for key in _COMPLIANCE_FIELDS:
                rule.pop(key, None)
            if (
                isinstance(forensic, list)
                and len(forensic) == 3
                and forensic[0] == "ordinary_scan_v1"
                and isinstance(forensic[1], dict)
                and isinstance(forensic[2], dict)
            ):
                rule.update({k: forensic[2][k] for k in _COMPLIANCE_FIELDS if k in forensic[2]})
                forensic = forensic[1]
            else:
                forensic = {}
        return {
            "id": row["id"],
            "symbol": row["symbol"],
            "name": row["name"],
            "primary_theme_slug": row["primary_theme_slug"],
            "secondary_themes": _loads(row["secondary_themes_json"], []),
            "lifecycle_stage": row["lifecycle_stage"],
            "verdict_tier": row["verdict_tier"],
            "business_purity": _loads(row["business_purity_json"], []),
            "beta_alpha_rule": rule,
            "forensic_layer2": forensic,
            "red_team_questions": _loads(row["red_team_questions_json"], []),
            "watchlist_rules": _loads(row["watchlist_rules_json"], {}),
            "seven_dim_overrides": _loads(row["seven_dim_overrides_json"], {}),
            "legacy_dossier_id": row["legacy_dossier_id"],
            "archived": bool(row["archived"]),
            "revision": int(row["revision"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_claim(row: sqlite3.Row) -> dict[str, Any]:
        claim = {
            "id": row["id"],
            "target_kind": row["target_kind"],
            "target_id": row["target_id"],
            "theme_node_id": row["theme_node_id"],
            "claim_kind": row["claim_kind"],
            "evidence_tier": row["evidence_tier"],
            "stance": row["stance"],
            "title": row["title"],
            "body": row["body"],
            "verify_metric": row["verify_metric"],
            "verify_deadline": row["verify_deadline"],
            "status": row["status"],
            "status_reason": row["status_reason"],
            "metrics_snapshot": _loads(row["metrics_snapshot_json"], {}),
            "source_id": row["source_id"],
            "source_label": row["source_label"],
            "source_date": row["source_date"],
            "intake_batch_id": row["intake_batch_id"],
            "conflict_group_id": row["conflict_group_id"],
            "conflict_resolved": bool(row["conflict_resolved"]),
            "resolution_note": row["resolution_note"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

        snapshot = claim["metrics_snapshot"]
        state = adjudication.condition_state(snapshot)
        if state is not None:
            claim["condition"] = state
            claim["needs_review"] = state["pending"]
            claim["review_version"] = adjudication.version(claim)
        if claim["id"].startswith("asset_") and "_promotion" in snapshot:
            claim["asset_ref"] = snapshot["_promotion"]["asset_ref"]
        return claim

    @staticmethod
    def _serialize_intake(row: sqlite3.Row, conn) -> dict[str, Any]:
        conflicts = _loads(row["detected_conflicts_json"], [])
        items = _loads(row["proposed_items_json"], [])
        refs = _loads(row["committed_refs_json"], {})
        if (
            conflicts
            or refs.get("claim_ids")
            or any(item.get("conflict_claim_ids") for item in items)
        ):
            protected = {r[0] for r in conn.execute("SELECT id FROM protected_claims")}

            def visible(cid):
                return (
                    isinstance(cid, str) and not cid.startswith("asset_") and cid not in protected
                )

            conflicts = [c for c in conflicts if visible(c.get("existing_claim_id"))]
            for item in items:
                if item.get("conflict_claim_ids"):
                    item["conflict_claim_ids"] = [
                        cid for cid in item["conflict_claim_ids"] if visible(cid)
                    ]
                    if (
                        not item["conflict_claim_ids"]
                        and item.get("severity") == "high"
                        and item.get("claim_kind", "thesis") == "thesis"
                    ):
                        item["severity"] = "medium"
            if refs.get("claim_ids"):
                refs["claim_ids"] = [cid for cid in refs["claim_ids"] if visible(cid)]
        return {
            "id": row["id"],
            "parent_batch_id": row["parent_batch_id"],
            "title": row["title"],
            "input_type": row["input_type"],
            "original_filename": row["original_filename"],
            "content_sha256": row["content_sha256"],
            "source_id": row["source_id"],
            "source_label": row["source_label"],
            "evidence_tier": row["evidence_tier"],
            "doc_date": row["doc_date"],
            "target_theme_slug": row["target_theme_slug"],
            "target_symbol": row["target_symbol"],
            "raw_excerpt": row["raw_excerpt"],
            "parse_meta": _loads(row["parse_meta_json"], {}),
            "separation": _loads(row["separation_json"], {}),
            "l0_crosscheck": _loads(row["l0_crosscheck_json"], []),
            "version_diff": _loads(row["version_diff_json"], {}),
            "detected_conflicts": conflicts,
            "proposed_items": items,
            "review_status": row["review_status"],
            "committed_refs": refs,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_source(row: sqlite3.Row) -> dict[str, Any]:
        total = int(row["total_intakes"] or 0)
        mismatches = int(row["l0_mismatch_count"] or 0)
        supported = int(row["claims_supported"] or 0)
        refuted = int(row["claims_refuted"] or 0)
        judged = supported + refuted
        return {
            "id": row["id"],
            "name": row["name"],
            "source_type": row["source_type"],
            "default_tier": row["default_tier"],
            "total_intakes": total,
            "l0_mismatch_count": mismatches,
            "l0_mismatch_rate": round(mismatches / total, 3) if total > 0 else 0.0,
            "claims_supported": supported,
            "claims_refuted": refuted,
            "hit_rate": round(supported / judged, 3) if judged > 0 else None,
            "win_rate_pct": round(supported / judged * 100.0, 1) if judged > 0 else None,
            "avg_alpha_60d_pct": row["avg_alpha_60d_pct"],
            "notes": row["notes"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _serialize_event(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "event_date": row["event_date"],
            "theme_slug": row["theme_slug"],
            "symbol": row["symbol"],
            "severity": row["severity"],
            "category": row["category"],
            "summary": row["summary"],
            "source_batch_id": row["source_batch_id"],
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ---------- Themes CRUD ----------

    def list_themes(
        self,
        *,
        domain: str | None = None,
        beta_stage: str | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if not include_archived:
                clauses.append("archived = 0")
            if domain:
                clauses.append("domain = ?")
                params.append(domain)
            if beta_stage:
                clauses.append("beta_stage = ?")
                params.append(beta_stage)
            if q:
                like = f"%{q.strip()}%"
                clauses.append("(name LIKE ? OR slug LIKE ? OR question LIKE ?)")
                params.extend([like, like, like])
            rows = conn.execute(
                f"SELECT * FROM logic_themes WHERE {' AND '.join(clauses)} ORDER BY CASE origin WHEN 'custom' THEN 0 WHEN 'seed_template' THEN 1 ELSE 2 END, updated_at DESC",
                params,
            ).fetchall()
            return [self._serialize_theme(r) for r in rows]

    def get_theme(self, slug: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (slug.strip().lower(),)
            ).fetchone()
            return self._serialize_theme(row) if row else None

    def create_theme(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self.write_tx() as conn:
            existing = conn.execute(
                "SELECT 1 FROM logic_themes WHERE slug = ?", (data["slug"],)
            ).fetchone()
            if existing:
                raise StoreError("主线 slug 已存在", "logic_theme_exists", 409)
            conn.execute(
                """
                INSERT INTO logic_themes (
                    slug, name, domain, origin, question, beta_stage, beta_note,
                    pricing_power_stage, valuation_anchor, forbidden_anchor,
                    global_anchors_json, sw1_industries_json, chain_json, nodes_json,
                    archived, revision, created_at, updated_at
                ) VALUES (?, ?, ?, 'custom', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?)
                """,
                (
                    data["slug"],
                    data["name"],
                    data["domain"],
                    data.get("question", ""),
                    data.get("beta_stage", "watch"),
                    data.get("beta_note", ""),
                    data.get("pricing_power_stage", "unknown"),
                    data.get("valuation_anchor", ""),
                    data.get("forbidden_anchor", ""),
                    _dumps(data.get("global_anchors", [])),
                    _dumps(data.get("sw1_industries", [])),
                    _dumps(data.get("chain", [])),
                    _dumps(data.get("nodes", [])),
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (data["slug"],)
            ).fetchone()
            return self._serialize_theme(row)

    def update_theme(self, slug: str, updates: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        expected_rev = updates.get("expected_revision")
        json_map = {
            "global_anchors": "global_anchors_json",
            "sw1_industries": "sw1_industries_json",
            "chain": "chain_json",
            "nodes": "nodes_json",
        }
        direct_fields = {
            "name",
            "domain",
            "question",
            "beta_stage",
            "beta_note",
            "pricing_power_stage",
            "valuation_anchor",
            "forbidden_anchor",
            "archived",
        }
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (slug.strip().lower(),)
            ).fetchone()
            if row is None:
                raise StoreError("主线不存在", "logic_theme_not_found", 404)
            current_rev = int(row["revision"])
            if expected_rev is not None and current_rev != expected_rev:
                raise StoreError(
                    "主线已被其他操作更新，请刷新后重试",
                    "logic_revision_conflict",
                    409,
                )
            set_clauses: list[str] = ["revision = ?", "updated_at = ?"]
            params: list[Any] = [current_rev + 1, now]
            for key, val in updates.items():
                if key == "expected_revision" or val is None:
                    continue
                if key in direct_fields:
                    set_clauses.append(f"{key} = ?")
                    params.append(int(val) if key == "archived" else val)
                elif key in json_map:
                    set_clauses.append(f"{json_map[key]} = ?")
                    params.append(_dumps(val))
            params.append(row["slug"])
            conn.execute(
                f"UPDATE logic_themes SET {', '.join(set_clauses)} WHERE slug = ?",
                params,
            )
            updated = conn.execute(
                "SELECT * FROM logic_themes WHERE slug = ?", (row["slug"],)
            ).fetchone()
            return self._serialize_theme(updated)

    # ---------- Entities CRUD ----------

    def _find_entity_row(self, conn: sqlite3.Connection, id_or_symbol: str) -> sqlite3.Row | None:
        key = id_or_symbol.strip()
        row = conn.execute("SELECT * FROM logic_entities WHERE id = ?", (key,)).fetchone()
        if row is not None:
            return row
        try:
            sym = normalize_logic_symbol(key)
        except ValueError:
            sym = key.upper()
        row = conn.execute("SELECT * FROM logic_entities WHERE symbol = ?", (sym,)).fetchone()
        if row is not None:
            return row
        return conn.execute(
            "SELECT * FROM logic_entities WHERE legacy_dossier_id = ?", (key,)
        ).fetchone()

    def get_entity(self, id_or_symbol: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = self._find_entity_row(conn, id_or_symbol)
            return self._serialize_entity(row, self._legacy_targets(conn)) if row else None

    def list_entities(
        self,
        *,
        stage: str | None = None,
        theme: str | None = None,
        verdict: str | None = None,
        q: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if not include_archived:
                clauses.append("archived = 0")
            if stage:
                if stage == "watchlist":
                    clauses.append(
                        "lifecycle_stage IN ('watchlist_dormant', 'watchlist_triggered')"
                    )
                else:
                    clauses.append("lifecycle_stage = ?")
                    params.append(stage)
            if theme:
                clauses.append("(primary_theme_slug = ? OR secondary_themes_json LIKE ?)")
                params.extend([theme, f'%"{theme}"%'])
            if verdict:
                clauses.append("verdict_tier = ?")
                params.append(verdict)
            if q:
                like = f"%{q.strip()}%"
                clauses.append("(symbol LIKE ? OR name LIKE ?)")
                params.extend([like, like])
            rows = conn.execute(
                f"SELECT * FROM logic_entities WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            legacy_targets = self._legacy_targets(conn)
            return [self._serialize_entity(r, legacy_targets) for r in rows]

    def create_entity(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        sym = normalize_logic_symbol(data["symbol"])
        ent_id = make_entity_id(sym)
        watchlist_rules = dict(data.get("watchlist_rules") or {})
        stage = data.get("lifecycle_stage", "tracking")
        if stage in {"watchlist_dormant", "watchlist_triggered"}:
            watchlist_rules.setdefault("short_term_only", True)
            if watchlist_rules.get("event_hit") and watchlist_rules.get("volume_hit"):
                stage = "watchlist_triggered"

        with self.write_tx() as conn:
            existing = conn.execute(
                "SELECT id FROM logic_entities WHERE symbol = ?", (sym,)
            ).fetchone()
            if existing:
                raise StoreError("该标的已存在于标的库中", "logic_entity_exists", 409)
            theme_slug = data.get("primary_theme_slug")
            if theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (theme_slug,)
                ).fetchone()
                if not t_ok:
                    raise StoreError("归属主线不存在", "logic_theme_not_found", 404)
            conn.execute(
                """
                INSERT INTO logic_entities (
                    id, symbol, name, primary_theme_slug, secondary_themes_json,
                    lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                    forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                    seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, 1, ?, ?)
                """,
                (
                    ent_id,
                    sym,
                    data["name"],
                    theme_slug,
                    _dumps(data.get("secondary_themes", [])),
                    stage,
                    data.get("verdict_tier", "unrated"),
                    _dumps(data.get("business_purity", [])),
                    _dumps(data.get("beta_alpha_rule", {})),
                    _dumps(data.get("forensic_layer2", {})),
                    _dumps(data.get("red_team_questions", [])),
                    _dumps(watchlist_rules),
                    _dumps(data.get("seven_dim_overrides", {})),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM logic_entities WHERE id = ?", (ent_id,)).fetchone()
            return self._serialize_entity(row, self._legacy_targets(conn))

    def ensure_entity(
        self,
        symbol: str,
        *,
        name: str | None = None,
        primary_theme_slug: str | None = None,
        lifecycle_stage: str = "tracking",
    ) -> dict[str, Any]:
        """Idempotently fetch or create an entity by symbol."""
        sym = normalize_logic_symbol(symbol)
        now = utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute("SELECT * FROM logic_entities WHERE symbol = ?", (sym,)).fetchone()
            if row is not None:
                return self._serialize_entity(row, self._legacy_targets(conn))
            theme_slug = None
            if primary_theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (primary_theme_slug,)
                ).fetchone()
                if t_ok:
                    theme_slug = primary_theme_slug
            ent_id = make_entity_id(sym)
            conn.execute(
                """
                INSERT INTO logic_entities (
                    id, symbol, name, primary_theme_slug, secondary_themes_json,
                    lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                    forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                    seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, '[]', ?, 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', NULL, 0, 1, ?, ?)
                """,
                (ent_id, sym, (name or sym), theme_slug, lifecycle_stage, now, now),
            )
            created = conn.execute(
                "SELECT * FROM logic_entities WHERE id = ?", (ent_id,)
            ).fetchone()
            return self._serialize_entity(created, self._legacy_targets(conn))

    def update_entity(
        self, id_or_symbol: str, updates: dict[str, Any], *, ordinary_scan=False
    ) -> dict[str, Any]:
        now = utc_now_iso()
        expected_rev = updates.get("expected_revision")
        json_map = {
            "secondary_themes": "secondary_themes_json",
            "business_purity": "business_purity_json",
            "beta_alpha_rule": "beta_alpha_rule_json",
            "forensic_layer2": "forensic_layer2_json",
            "red_team_questions": "red_team_questions_json",
            "watchlist_rules": "watchlist_rules_json",
            "seven_dim_overrides": "seven_dim_overrides_json",
        }
        direct_fields = {
            "name",
            "primary_theme_slug",
            "lifecycle_stage",
            "verdict_tier",
            "archived",
        }
        with self.write_tx() as conn:
            row = self._find_entity_row(conn, id_or_symbol)
            if row is None:
                raise StoreError("标的不存在", "logic_entity_not_found", 404)
            current_rev = int(row["revision"])
            if expected_rev is not None and current_rev != expected_rev:
                raise StoreError(
                    "标的已被其他操作更新，请刷新后重试",
                    "logic_revision_conflict",
                    409,
                )
            merged_updates = dict(updates)
            if row["id"] in self._legacy_targets(conn):
                if ordinary_scan:
                    # The public create/patch models accept objects only, never this array.
                    rule = merged_updates["beta_alpha_rule"]
                    compliance = {k: rule[k] for k in _COMPLIANCE_FIELDS if k in rule}
                    merged_updates["forensic_layer2"] = [
                        "ordinary_scan_v1",
                        merged_updates["forensic_layer2"],
                        compliance,
                    ]
                elif merged_updates.get("forensic_layer2") is not None:
                    raise StoreError("请通过重新扫描更新历史取证", "logic_scan_required", 409)
            if merged_updates.get("primary_theme_slug"):
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?",
                    (merged_updates["primary_theme_slug"],),
                ).fetchone()
                if not t_ok:
                    raise StoreError("归属主线不存在", "logic_theme_not_found", 404)

            # Auto-promote dormant watchlist to triggered when dual triggers both hit
            if (
                "watchlist_rules" in merged_updates
                and merged_updates["watchlist_rules"] is not None
            ):
                wl = dict(merged_updates["watchlist_rules"])
                cur_stage = merged_updates.get("lifecycle_stage") or row["lifecycle_stage"]
                if cur_stage in {"watchlist_dormant", "watchlist_triggered"}:
                    wl.setdefault("short_term_only", True)
                merged_updates["watchlist_rules"] = wl
                if (
                    merged_updates.get("lifecycle_stage") is None
                    and row["lifecycle_stage"] == "watchlist_dormant"
                    and wl.get("event_hit")
                    and wl.get("volume_hit")
                ):
                    merged_updates["lifecycle_stage"] = "watchlist_triggered"

            set_clauses: list[str] = ["revision = ?", "updated_at = ?"]
            params: list[Any] = [current_rev + 1, now]
            for key, val in merged_updates.items():
                if key == "expected_revision":
                    continue
                if val is None and key != "primary_theme_slug":
                    continue
                if key in direct_fields:
                    set_clauses.append(f"{key} = ?")
                    params.append(int(val) if key == "archived" else val)
                elif key in json_map:
                    set_clauses.append(f"{json_map[key]} = ?")
                    params.append(_dumps(val))
            params.append(row["id"])
            conn.execute(
                f"UPDATE logic_entities SET {', '.join(set_clauses)} WHERE id = ?",
                params,
            )
            updated = conn.execute(
                "SELECT * FROM logic_entities WHERE id = ?", (row["id"],)
            ).fetchone()
            return self._serialize_entity(updated, self._legacy_targets(conn))

    def upsert_resonance(
        self,
        id_or_symbol: str,
        overrides: dict[str, Any],
        *,
        name: str | None = None,
        primary_theme_slug: str | None = None,
        expected_revision: int | None = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.write_tx() as conn:
            row = self._find_entity_row(conn, id_or_symbol)
            if row is None:
                sym = normalize_logic_symbol(id_or_symbol)
                ent_id = make_entity_id(sym)
                theme_slug = None
                if primary_theme_slug:
                    t_ok = conn.execute(
                        "SELECT 1 FROM logic_themes WHERE slug = ?", (primary_theme_slug,)
                    ).fetchone()
                    if t_ok:
                        theme_slug = primary_theme_slug
                conn.execute(
                    """
                    INSERT INTO logic_entities (
                        id, symbol, name, primary_theme_slug, secondary_themes_json,
                        lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                        forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                        seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', ?, NULL, 0, 1, ?, ?)
                    """,
                    (ent_id, sym, name or sym, theme_slug, _dumps(overrides), now, now),
                )
                created = conn.execute(
                    "SELECT * FROM logic_entities WHERE id = ?", (ent_id,)
                ).fetchone()
                return self._serialize_entity(created, self._legacy_targets(conn))

            current_rev = int(row["revision"])
            if expected_revision is not None and current_rev != expected_revision:
                raise StoreError(
                    "标的七维共振已被其他操作修订，请刷新后重试",
                    "logic_revision_conflict",
                    409,
                )
            existing_ov = _loads(row["seven_dim_overrides_json"], {})
            merged = dict(overrides) if replace else {**existing_ov, **overrides}
            conn.execute(
                """
                UPDATE logic_entities
                SET seven_dim_overrides_json = ?, revision = ?, updated_at = ?
                WHERE id = ?
                """,
                (_dumps(merged), current_rev + 1, now, row["id"]),
            )
            updated = conn.execute(
                "SELECT * FROM logic_entities WHERE id = ?", (row["id"],)
            ).fetchone()
            return self._serialize_entity(updated, self._legacy_targets(conn))

    # ---------- Sources Credits ----------

    def _upsert_source_in_tx(
        self,
        conn: sqlite3.Connection,
        name: str,
        *,
        source_type: str = "sellside",
        default_tier: str = "L2",
        inc_intakes: int = 0,
        inc_mismatches: int = 0,
        inc_supported: int = 0,
        inc_refuted: int = 0,
    ) -> str | None:
        cleaned = str(name or "").strip()
        if not cleaned:
            return None
        now = utc_now_iso()
        row = conn.execute(
            "SELECT * FROM logic_source_credits WHERE name = ?", (cleaned,)
        ).fetchone()
        if row is None:
            sid = f"src_{uuid4().hex[:16]}"
            conn.execute(
                """
                INSERT INTO logic_source_credits (
                    id, name, source_type, default_tier, total_intakes,
                    l0_mismatch_count, claims_supported, claims_refuted,
                    avg_alpha_60d_pct, notes, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, '', ?, ?)
                """,
                (
                    sid,
                    cleaned,
                    source_type,
                    default_tier,
                    max(0, inc_intakes),
                    max(0, inc_mismatches),
                    max(0, inc_supported),
                    max(0, inc_refuted),
                    now,
                    now,
                ),
            )
            return sid
        sid = str(row["id"])
        if any((inc_intakes, inc_mismatches, inc_supported, inc_refuted)):
            conn.execute(
                """
                UPDATE logic_source_credits
                SET total_intakes = MAX(0, total_intakes + ?),
                    l0_mismatch_count = MAX(0, l0_mismatch_count + ?),
                    claims_supported = MAX(0, claims_supported + ?),
                    claims_refuted = MAX(0, claims_refuted + ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (inc_intakes, inc_mismatches, inc_supported, inc_refuted, now, sid),
            )
        return sid

    def list_sources(self) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM logic_source_credits WHERE id NOT IN (SELECT id FROM protected_sources) ORDER BY total_intakes DESC, claims_supported DESC, name ASC"
            ).fetchall()
            return [self._serialize_source(r) for r in rows]

    # ---------- Claims & Conflict Detection ----------

    def _insert_claim_in_tx(
        self,
        conn: sqlite3.Connection,
        data: dict[str, Any],
        *,
        promotion=None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        snapshot = dict(data.get("metrics_snapshot") or {})
        for key in ("_promotion", "_condition", adjudication.STATE_KEY):
            snapshot.pop(key, None)
        if promotion:
            snapshot["_promotion"] = promotion
        claim_id = data.get("id") or f"clm_{uuid4().hex[:16]}"
        if not promotion and claim_id.startswith("asset_"):
            adjudication.deny()
        target_kind = data["target_kind"]
        target_id = data["target_id"]
        stance = data.get("stance", "neutral")
        if "_discovery" in (data.get("metrics_snapshot") or {}) and not claim_id.startswith(
            "intel_"
        ):
            raise StoreError("情报来源须由待办生成", "discovery_claim_reserved", 422)

        source_id = data.get("source_id")
        if not promotion and not source_id and data.get("source_label"):
            source_id = self._upsert_source_in_tx(
                conn,
                data["source_label"],
                source_type=data.get("source_type", "sellside"),
                default_tier=data.get("evidence_tier", "L2"),
            )

        conflict_group_id = data.get("conflict_group_id")
        if (
            conflict_group_id
            and conn.execute(
                "SELECT 1 FROM protected_claims WHERE conflict_group_id=?", (conflict_group_id,)
            ).fetchone()
        ):
            adjudication.deny()
        if not promotion and stance in {"bullish", "bearish"} and not conflict_group_id:
            opposite = "bearish" if stance == "bullish" else "bullish"
            peers = conn.execute(
                """
                SELECT id, conflict_group_id, created_at, source_date
                FROM ordinary_claims
                WHERE target_kind = ? AND target_id = ?
                  AND stance = ? AND status IN ('open', 'overdue')
                  AND mixed_group = 0 AND conflict_resolved = 0
                ORDER BY created_at DESC
                LIMIT 10
                """,
                (target_kind, target_id, opposite),
            ).fetchall()
            if peers:
                existing_gid = next(
                    (str(p["conflict_group_id"]) for p in peers if p["conflict_group_id"]),
                    None,
                )
                conflict_group_id = existing_gid or f"cfg_{uuid4().hex[:12]}"
                for p in peers:
                    if not p["conflict_group_id"]:
                        conn.execute(
                            "UPDATE logic_claims SET conflict_group_id = ?, updated_at = ? WHERE id = ? AND COALESCE(conflict_group_id, '') = ''",
                            (conflict_group_id, now, p["id"]),
                        )

        conn.execute(
            """
            INSERT INTO logic_claims (
                id, target_kind, target_id, theme_node_id, claim_kind, evidence_tier,
                stance, title, body, verify_metric, verify_deadline, status, status_reason,
                metrics_snapshot_json, source_id, source_label, source_date, intake_batch_id,
                conflict_group_id, conflict_resolved, resolution_note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?, ?)
            """,
            (
                claim_id,
                target_kind,
                target_id,
                data.get("theme_node_id"),
                data.get("claim_kind", "thesis"),
                data.get("evidence_tier", "L2"),
                stance,
                data["title"],
                data.get("body", ""),
                data.get("verify_metric", ""),
                data.get("verify_deadline"),
                data.get("status", "open"),
                data.get("status_reason", ""),
                _dumps(snapshot),
                source_id,
                data.get("source_label", ""),
                data.get("source_date"),
                data.get("intake_batch_id"),
                conflict_group_id,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM logic_claims WHERE id = ?", (claim_id,)).fetchone()
        return self._serialize_claim(row)

    def create_claim(self, data: dict[str, Any]) -> dict[str, Any]:
        with self.write_tx() as conn:
            return self._insert_claim_in_tx(conn, data)

    def condition_target(self, claim_id):
        with condition_guard(self._account, claim_id) as validate, self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM ordinary_claims WHERE id=? AND target_kind='entity'",
                (claim_id,),
            ).fetchone()
            if row and validate:
                validate(_loads(row["metrics_snapshot_json"], {}))
            return (
                (row["target_id"], adjudication.version(self._serialize_claim(row)))
                if row
                else None
            )

    def update_claim(
        self,
        claim_id: str,
        updates: dict[str, Any],
        *,
        observed=None,
        review=None,
        observation_version=None,
    ) -> dict[str, Any]:
        checking = observed is not None or review is not None
        with (
            condition_guard(self._account, claim_id if checking else "") as validate,
            self.write_tx() as conn,
        ):
            row = conn.execute("SELECT * FROM ordinary_claims WHERE id = ?", (claim_id,)).fetchone()
            if row is None:
                raise StoreError("命题不存在", "logic_claim_not_found", 404)
            archive = review is not None and review.decision == "archive_invalid"
            if validate:
                try:
                    validate(_loads(row["metrics_snapshot_json"], {}))
                except StoreError as exc:
                    if not archive or exc.code not in (
                        "discovery_claim_denied",
                        "discovery_claim_conflict",
                    ):
                        raise
                else:
                    if archive:
                        raise StoreError("当前情报关联仍有效", "logic_review_conflict", 409)
            elif archive:
                raise StoreError("仅可归档失效情报观察", "logic_review_conflict", 409)
            if observed is not None and (observation_version is not None or validate):
                current = self._serialize_claim(row)
                if observation_version != adjudication.version(current):
                    state = current.get("condition") or {}
                    if not state.get("invalidated") and state.get("observation") == observed:
                        return current
                    raise StoreError("取数期间主张已变化，请重新检查", "logic_review_conflict", 409)
            if row["mixed_group"] and {"resolution_note", "conflict_resolved"}.intersection(
                updates
            ):
                raise StoreError("历史混组裁决不可修改", "logic_legacy_conflict", 409)
            return self._update_claim_in_tx(conn, row, updates, observed=observed, review=review)

    def _update_claim_in_tx(
        self, conn, row, updates, *, observed=None, review=None, promoted=False
    ):
        claim_id = row["id"]
        now = utc_now_iso()
        claim = self._serialize_claim(row)
        if observed is not None or review is not None:
            updates = adjudication.transition(claim, observed, review, now)
            if updates is None:
                return claim
            conn.execute(
                "UPDATE logic_claims SET metrics_snapshot_json=? WHERE id=?",
                (_dumps(claim["metrics_snapshot"]), claim_id),
            )
        elif claim.get("needs_review") and set(updates).intersection(
            {"status", "status_reason", "body", "title", "stance", "verify_metric"}
        ):
            raise StoreError("请先裁决待复核条件", "logic_review_required", 409)
        prev_status = str(row["status"])
        new_status = updates.get("status") or prev_status

        set_clauses: list[str] = ["updated_at = ?"]
        params: list[Any] = [now]
        for key in (
            "status",
            "status_reason",
            "evidence_tier",
            "stance",
            "title",
            "body",
            "verify_metric",
            "verify_deadline",
            "resolution_note",
        ):
            if key in updates and updates[key] is not None:
                set_clauses.append(f"{key} = ?")
                params.append(updates[key])
        if "conflict_resolved" in updates and updates["conflict_resolved"] is not None:
            set_clauses.append("conflict_resolved = ?")
            params.append(1 if updates["conflict_resolved"] else 0)
        params.append(claim_id)
        conn.execute(
            f"UPDATE logic_claims SET {', '.join(set_clauses)} WHERE id = ?",
            params,
        )

        # Resolve entire conflict group if requested
        if (
            updates.get("conflict_resolved") is True
            and updates.get("resolve_group", True)
            and row["conflict_group_id"]
        ):
            note = updates.get("resolution_note") or row["resolution_note"] or ""
            conn.execute(
                """
                UPDATE logic_claims
                SET conflict_resolved = 1,
                    resolution_note = CASE WHEN resolution_note = '' THEN ? ELSE resolution_note END,
                    updated_at = ?
                WHERE conflict_group_id = ? AND id IN (SELECT id FROM ordinary_claims)
                """,
                (note, now, row["conflict_group_id"]),
            )

        # Update source credits when transitioning into supported/refuted
        if not promoted and new_status != prev_status and (row["source_id"] or row["source_label"]):
            inc_sup = 1 if new_status == "supported" else (-1 if prev_status == "supported" else 0)
            inc_ref = 1 if new_status == "refuted" else (-1 if prev_status == "refuted" else 0)
            if inc_sup or inc_ref:
                if row["source_id"]:
                    conn.execute(
                        """
                        UPDATE logic_source_credits
                        SET claims_supported = MAX(0, claims_supported + ?),
                            claims_refuted = MAX(0, claims_refuted + ?),
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (inc_sup, inc_ref, now, row["source_id"]),
                    )
                elif row["source_label"]:
                    self._upsert_source_in_tx(
                        conn,
                        row["source_label"],
                        inc_supported=max(0, inc_sup),
                        inc_refuted=max(0, inc_ref),
                    )

        table = "logic_claims" if promoted else "ordinary_claims"
        updated = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (claim_id,)).fetchone()
        return self._serialize_claim(updated)

    def list_claims(
        self,
        *,
        target_kind: str | None = None,
        target_id: str | None = None,
        status_in: tuple[str, ...] | None = None,
        unresolved_conflicts_only: bool = False,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if target_kind:
                clauses.append("target_kind = ?")
                params.append(target_kind)
            if target_id:
                clauses.append("target_id = ?")
                params.append(target_id)
            if status_in:
                placeholders = ",".join("?" for _ in status_in)
                clauses.append(f"status IN ({placeholders})")
                params.extend(status_in)
            if unresolved_conflicts_only:
                clauses.append("conflict_group_id IS NOT NULL AND conflict_resolved = 0")
            rows = conn.execute(
                f"SELECT * FROM ordinary_claims WHERE {' AND '.join(clauses)} ORDER BY created_at DESC",
                params,
            ).fetchall()
            return [self._serialize_claim(r) for r in rows]

    def find_opposite_open_claims(
        self,
        *,
        target_kind: str,
        target_id: str,
        stance: str,
        within_days: int = 45,
    ) -> list[dict[str, Any]]:
        if stance not in {"bullish", "bearish"}:
            return []
        opposite = "bearish" if stance == "bullish" else "bullish"
        with self.read_conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM ordinary_claims
                WHERE target_kind = ? AND target_id = ?
                  AND stance = ? AND status IN ('open', 'overdue')
                  AND mixed_group = 0 AND conflict_resolved = 0
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (target_kind, target_id, opposite),
            ).fetchall()
            result: list[dict[str, Any]] = []
            cutoff_ts = time.time() - within_days * 86400
            for r in rows:
                item = self._serialize_claim(r)
                # Keep if source_date or created_at is within 45 days (or undated)
                try:
                    dt_str = (item.get("source_date") or item.get("created_at") or "")[:10]
                    if dt_str and len(dt_str) == 10:
                        ts = datetime.fromisoformat(dt_str).replace(tzinfo=UTC).timestamp()
                        if ts < cutoff_ts:
                            continue
                except ValueError:
                    pass
                result.append(item)
            return result

    # ---------- Intake Batches ----------

    def save_intake_batch(
        self,
        batch: dict[str, Any],
        *,
        source_type: str = "sellside",
        has_l0_mismatch: bool = False,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        bid = batch.get("id") or f"inb_{uuid4().hex[:16]}"
        with self.write_tx() as conn:
            source_id = batch.get("source_id")
            if not source_id and batch.get("source_label"):
                source_id = self._upsert_source_in_tx(
                    conn,
                    batch["source_label"],
                    source_type=source_type,
                    default_tier=batch.get("evidence_tier", "L2"),
                    inc_intakes=1,
                    inc_mismatches=1 if has_l0_mismatch else 0,
                )
            conn.execute(
                """
                INSERT INTO logic_intake_batches (
                    id, parent_batch_id, title, input_type, original_filename, content_sha256,
                    source_id, source_label, evidence_tier, doc_date, target_theme_slug,
                    target_symbol, raw_excerpt, parse_meta_json, separation_json,
                    l0_crosscheck_json, version_diff_json, detected_conflicts_json,
                    proposed_items_json, review_status, committed_refs_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bid,
                    batch.get("parent_batch_id"),
                    batch["title"],
                    batch["input_type"],
                    batch.get("original_filename", ""),
                    batch["content_sha256"],
                    source_id,
                    batch.get("source_label", ""),
                    batch.get("evidence_tier", "L2"),
                    batch.get("doc_date"),
                    batch.get("target_theme_slug"),
                    batch.get("target_symbol"),
                    batch.get("raw_excerpt", ""),
                    _dumps(batch.get("parse_meta", {})),
                    _dumps(batch.get("separation", {})),
                    _dumps(batch.get("l0_crosscheck", [])),
                    _dumps(batch.get("version_diff", {})),
                    _dumps(batch.get("detected_conflicts", [])),
                    _dumps(batch.get("proposed_items", [])),
                    batch.get("review_status", "pending"),
                    _dumps(batch.get("committed_refs", {})),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM logic_intake_batches WHERE id = ?", (bid,)).fetchone()
            return self._serialize_intake(row, conn)

    def get_intake_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                return None
            item = self._serialize_intake(row, conn)
            if item["input_type"] == "zip_parent":
                children = conn.execute(
                    "SELECT * FROM logic_intake_batches WHERE parent_batch_id = ? ORDER BY created_at ASC",
                    (batch_id,),
                ).fetchall()
                item["children"] = [self._serialize_intake(c, conn) for c in children]
            return item

    def list_intake_batches(
        self,
        *,
        review_status: str | None = None,
        target_symbol: str | None = None,
        target_theme_slug: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["input_type != 'zip_parent' OR parent_batch_id IS NULL"]
            params: list[Any] = []
            if review_status:
                clauses.append("review_status = ?")
                params.append(review_status)
            if target_symbol:
                clauses.append("target_symbol = ?")
                params.append(normalize_logic_symbol(target_symbol))
            if target_theme_slug:
                clauses.append("target_theme_slug = ?")
                params.append(target_theme_slug)
            params.append(max(1, min(int(limit), 200)))
            rows = conn.execute(
                f"SELECT * FROM logic_intake_batches WHERE {' AND '.join(clauses)} ORDER BY COALESCE(doc_date, created_at) DESC, created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._serialize_intake(r, conn) for r in rows]

    def find_intake_by_sha256(self, content_sha256: str) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE content_sha256 = ? ORDER BY created_at DESC LIMIT 1",
                (content_sha256,),
            ).fetchone()
            return self._serialize_intake(row, conn) if row else None

    def get_latest_intake_for_symbol(
        self,
        symbol: str,
        *,
        exclude_batch_id: str | None = None,
    ) -> dict[str, Any] | None:
        sym = normalize_logic_symbol(symbol)
        with self.read_conn() as conn:
            if exclude_batch_id:
                row = conn.execute(
                    """
                    SELECT * FROM logic_intake_batches
                    WHERE target_symbol = ? AND id != ? AND review_status != 'discarded'
                    ORDER BY COALESCE(doc_date, substr(created_at, 1, 10)) DESC, created_at DESC
                    LIMIT 1
                    """,
                    (sym, exclude_batch_id),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM logic_intake_batches
                    WHERE target_symbol = ? AND review_status != 'discarded'
                    ORDER BY COALESCE(doc_date, substr(created_at, 1, 10)) DESC, created_at DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
            return self._serialize_intake(row, conn) if row else None

    def update_intake_proposed_items(
        self,
        batch_id: str,
        proposed_items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT id FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)
            conn.execute(
                "UPDATE logic_intake_batches SET proposed_items_json = ?, updated_at = ? WHERE id = ?",
                (_dumps(proposed_items), now, batch_id),
            )
            updated = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            return self._serialize_intake(updated, conn)

    def commit_intake_batch(
        self,
        batch_id: str,
        *,
        items: list[dict[str, Any]],
        target_theme_slug: str | None = None,
        target_symbol: str | None = None,
        target_name: str | None = None,
        source_label: str | None = None,
        source_type: str = "sellside",
        evidence_tier: str | None = None,
        doc_date: str | None = None,
        discard: bool = False,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if row is None:
                raise StoreError("拆解批次不存在", "logic_intake_not_found", 404)
            if discard:
                conn.execute(
                    "UPDATE logic_intake_batches SET review_status = 'discarded', updated_at = ? WHERE id = ?",
                    (now, batch_id),
                )
                updated = conn.execute(
                    "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
                ).fetchone()
                return self._serialize_intake(updated, conn)

            eff_theme = target_theme_slug or row["target_theme_slug"]
            if eff_theme:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (eff_theme,)
                ).fetchone()
                if not t_ok:
                    eff_theme = None

            eff_symbol = target_symbol or row["target_symbol"]
            eff_source = source_label if source_label is not None else row["source_label"]
            eff_tier = evidence_tier or row["evidence_tier"] or "L2"
            eff_doc_date = doc_date or row["doc_date"]
            source_id = row["source_id"]
            if eff_source:
                source_id = self._upsert_source_in_tx(
                    conn,
                    eff_source,
                    source_type=source_type,
                    default_tier=eff_tier,
                )

            entity_id: str | None = None
            created_entity_ids: list[str] = []
            created_claim_ids: list[str] = []
            created_event_ids: list[str] = []

            if eff_symbol:
                sym = normalize_logic_symbol(eff_symbol)
                ent_row = conn.execute(
                    "SELECT * FROM logic_entities WHERE symbol = ?", (sym,)
                ).fetchone()
                if ent_row is None:
                    entity_id = make_entity_id(sym)
                    conn.execute(
                        """
                        INSERT INTO logic_entities (
                            id, symbol, name, primary_theme_slug, secondary_themes_json,
                            lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                            forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                            seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', NULL, 0, 1, ?, ?)
                        """,
                        (entity_id, sym, target_name or sym, eff_theme, now, now),
                    )
                    created_entity_ids.append(entity_id)
                else:
                    entity_id = str(ent_row["id"])
                    if eff_theme and not ent_row["primary_theme_slug"]:
                        conn.execute(
                            "UPDATE logic_entities SET primary_theme_slug = ?, revision = revision + 1, updated_at = ? WHERE id = ?",
                            (eff_theme, now, entity_id),
                        )

            for item in items:
                if not item.get("checked", True):
                    continue
                item_type = item.get("item_type", "claim")
                if item_type == "event_window":
                    ev_id = f"evt_{uuid4().hex[:16]}"
                    ev_date = (
                        item.get("event_date")
                        or item.get("verify_deadline")
                        or eff_doc_date
                        or now[:10]
                    )
                    conn.execute(
                        """
                        INSERT INTO logic_event_windows (
                            id, title, event_date, theme_slug, symbol, severity, category,
                            summary, source_batch_id, status, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'upcoming', ?, ?)
                        """,
                        (
                            ev_id,
                            item["title"],
                            ev_date,
                            eff_theme,
                            eff_symbol,
                            item.get("severity", "medium"),
                            item.get("event_category", "catalyst"),
                            item.get("body", ""),
                            batch_id,
                            now,
                            now,
                        ),
                    )
                    created_event_ids.append(ev_id)
                elif item_type == "entity_update" and entity_id:
                    set_bits: list[str] = ["revision = revision + 1", "updated_at = ?"]
                    u_params: list[Any] = [now]
                    if item.get("verdict_tier"):
                        set_bits.append("verdict_tier = ?")
                        u_params.append(item["verdict_tier"])
                    if item.get("lifecycle_stage"):
                        set_bits.append("lifecycle_stage = ?")
                        u_params.append(item["lifecycle_stage"])
                    u_params.append(entity_id)
                    conn.execute(
                        f"UPDATE logic_entities SET {', '.join(set_bits)} WHERE id = ?",
                        u_params,
                    )
                else:
                    t_kind = item.get("target_kind") or ("entity" if entity_id else "theme")
                    t_id = item.get("target_id")
                    if not t_id:
                        if t_kind == "entity" and entity_id:
                            t_id = entity_id
                        elif eff_theme:
                            t_kind = "theme"
                            t_id = eff_theme
                        elif entity_id:
                            t_kind = "entity"
                            t_id = entity_id
                        else:
                            continue
                    # Resolve symbol passed as target_id to entity_id if needed
                    if t_kind == "entity" and not t_id.startswith("ent_"):
                        found_ent = self._find_entity_row(conn, t_id)
                        if found_ent is not None:
                            t_id = str(found_ent["id"])
                        else:
                            try:
                                norm_s = normalize_logic_symbol(t_id)
                                new_eid = make_entity_id(norm_s)
                                conn.execute(
                                    """
                                    INSERT OR IGNORE INTO logic_entities (
                                        id, symbol, name, primary_theme_slug, secondary_themes_json,
                                        lifecycle_stage, verdict_tier, business_purity_json, beta_alpha_rule_json,
                                        forensic_layer2_json, red_team_questions_json, watchlist_rules_json,
                                        seven_dim_overrides_json, legacy_dossier_id, archived, revision,
                                        created_at, updated_at
                                    ) VALUES (?, ?, ?, ?, '[]', 'tracking', 'unrated', '[]', '{}', '{}', '[]', '{}', '{}', NULL, 0, 1, ?, ?)
                                    """,
                                    (new_eid, norm_s, norm_s, eff_theme, now, now),
                                )
                                t_id = new_eid
                                created_entity_ids.append(new_eid)
                            except ValueError:
                                pass

                    created_claim = self._insert_claim_in_tx(
                        conn,
                        {
                            "target_kind": t_kind,
                            "target_id": t_id,
                            "theme_node_id": item.get("theme_node_id"),
                            "claim_kind": item.get("claim_kind", "thesis"),
                            "evidence_tier": item.get("evidence_tier") or eff_tier,
                            "stance": item.get("stance", "neutral"),
                            "title": item["title"],
                            "body": item.get("body", ""),
                            "verify_metric": item.get("verify_metric", ""),
                            "verify_deadline": item.get("verify_deadline"),
                            "metrics_snapshot": item.get("metrics_snapshot", {}),
                            "source_id": source_id,
                            "source_label": eff_source,
                            "source_date": eff_doc_date,
                            "intake_batch_id": batch_id,
                        },
                    )
                    created_claim_ids.append(created_claim["id"])

            committed_refs = {
                "theme_slug": eff_theme,
                "entity_id": entity_id,
                "created_entity_ids": created_entity_ids,
                "claim_ids": created_claim_ids,
                "event_ids": created_event_ids,
            }
            conn.execute(
                """
                UPDATE logic_intake_batches
                SET review_status = 'committed',
                    target_theme_slug = ?,
                    target_symbol = ?,
                    source_id = ?,
                    source_label = ?,
                    evidence_tier = ?,
                    doc_date = ?,
                    proposed_items_json = ?,
                    committed_refs_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    eff_theme,
                    eff_symbol,
                    source_id,
                    eff_source,
                    eff_tier,
                    eff_doc_date,
                    _dumps(items),
                    _dumps(committed_refs),
                    now,
                    batch_id,
                ),
            )
            updated = conn.execute(
                "SELECT * FROM logic_intake_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            return self._serialize_intake(updated, conn)

    # ---------- Event Windows ----------

    def list_events(
        self,
        *,
        theme_slug: str | None = None,
        symbol: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if theme_slug:
                clauses.append("theme_slug = ?")
                params.append(theme_slug)
            if symbol:
                clauses.append("symbol = ?")
                params.append(normalize_logic_symbol(symbol))
            if status:
                clauses.append("status = ?")
                params.append(status)
            rows = conn.execute(
                f"SELECT * FROM logic_event_windows WHERE {' AND '.join(clauses)} ORDER BY event_date ASC, created_at DESC",
                params,
            ).fetchall()
            return [self._serialize_event(r) for r in rows]

    def create_event(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        ev_id = f"evt_{uuid4().hex[:16]}"
        with self.write_tx() as conn:
            theme_slug = data.get("theme_slug")
            if theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (theme_slug,)
                ).fetchone()
                if not t_ok:
                    raise StoreError("关联主线不存在", "logic_theme_not_found", 404)
            conn.execute(
                """
                INSERT INTO logic_event_windows (
                    id, title, event_date, theme_slug, symbol, severity, category,
                    summary, source_batch_id, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ev_id,
                    data["title"],
                    data["event_date"],
                    theme_slug,
                    data.get("symbol"),
                    data.get("severity", "medium"),
                    data.get("category", "catalyst"),
                    data.get("summary", ""),
                    data.get("source_batch_id"),
                    data.get("status", "upcoming"),
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM logic_event_windows WHERE id = ?", (ev_id,)
            ).fetchone()
            return self._serialize_event(row)

    def update_event(self, event_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT * FROM logic_event_windows WHERE id = ?", (event_id,)
            ).fetchone()
            if row is None:
                raise StoreError("硬事件不存在", "logic_event_not_found", 404)
            if updates.get("theme_slug"):
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (updates["theme_slug"],)
                ).fetchone()
                if not t_ok:
                    raise StoreError("关联主线不存在", "logic_theme_not_found", 404)
            set_clauses = ["updated_at = ?"]
            params: list[Any] = [now]
            for key in (
                "title",
                "event_date",
                "theme_slug",
                "symbol",
                "severity",
                "category",
                "summary",
                "status",
            ):
                if key in updates and updates[key] is not None:
                    set_clauses.append(f"{key} = ?")
                    params.append(updates[key])
            params.append(event_id)
            conn.execute(
                f"UPDATE logic_event_windows SET {', '.join(set_clauses)} WHERE id = ?",
                params,
            )
            updated = conn.execute(
                "SELECT * FROM logic_event_windows WHERE id = ?", (event_id,)
            ).fetchone()
            return self._serialize_event(updated)

    # ---------- Radar Snapshots ----------

    def save_radar_snapshot(
        self,
        payload: dict[str, Any],
        *,
        computed_at: str | None = None,
    ) -> dict[str, Any]:
        ts = computed_at or utc_now_iso()
        snap_id = f"rad_ordinary_{uuid4().hex[:16]}"
        to_store = {**payload, "snapshot_id": snap_id, "computed_at": ts}
        with self.write_tx() as conn:
            conn.execute(
                """
                INSERT INTO logic_radar_snapshots (id, computed_at, payload_json)
                VALUES (?, ?, ?)
                """,
                (snap_id, ts, _dumps(to_store)),
            )
            # Keep at most 30 recent snapshots to keep WAL DB compact
            conn.execute("""
                DELETE FROM logic_radar_snapshots
                WHERE id NOT IN (
                    SELECT id FROM logic_radar_snapshots
                    ORDER BY computed_at DESC, rowid DESC
                    LIMIT 30
                )
                """)
        return {"id": snap_id, "computed_at": ts, "payload": to_store}

    def get_latest_radar_snapshot(self) -> dict[str, Any] | None:
        with self.read_conn() as conn:
            row = conn.execute("""
                SELECT id, computed_at, payload_json
                FROM logic_radar_snapshots
                WHERE id GLOB 'rad_ordinary_*' OR NOT EXISTS (SELECT 1 FROM legacy_promotions)
                ORDER BY computed_at DESC, rowid DESC
                LIMIT 1
                """).fetchone()
            if row is None:
                return None
            parsed = _loads(row["payload_json"], {})
            if not isinstance(parsed, dict):
                parsed = {}
            parsed["snapshot_id"] = str(row["id"])
            parsed["computed_at"] = str(row["computed_at"])
            return {
                "id": str(row["id"]),
                "computed_at": str(row["computed_at"]),
                "payload": parsed,
            }

    # ---------- Cockpit Journal Links & Attribution ----------

    @staticmethod
    def _serialize_journal_link(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "entry_id": row["entry_id"],
            "symbol": row["symbol"],
            "theme_slug": row["theme_slug"],
            "entity_id": row["entity_id"],
            "claim_id": row["claim_id"],
            "source_id": row["source_id"],
            "stock_return_pct": row["stock_return_pct"],
            "sector_beta_pct": row["sector_beta_pct"],
            "alpha_return_pct": row["alpha_return_pct"],
            "computed_at": row["computed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def upsert_journal_link(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        entry_id = str(data["entry_id"]).strip()
        sym = normalize_logic_symbol(data["symbol"])
        theme_slug = data.get("theme_slug")
        entity_id = data.get("entity_id")
        claim_id = data.get("claim_id")
        source_id = data.get("source_id")
        stock_ret = data.get("stock_return_pct")
        sector_beta = data.get("sector_beta_pct")
        alpha_ret = data.get("alpha_return_pct")
        if alpha_ret is None and stock_ret is not None and sector_beta is not None:
            alpha_ret = round(float(stock_ret) - float(sector_beta), 2)
        computed_at = now if alpha_ret is not None else None

        with self.write_tx() as conn:
            if entity_id:
                ent_row = self._find_entity_row(conn, entity_id)
                if ent_row is not None:
                    entity_id = str(ent_row["id"])
                    if not theme_slug and ent_row["primary_theme_slug"]:
                        theme_slug = str(ent_row["primary_theme_slug"])
            else:
                ent_row = conn.execute(
                    "SELECT id, primary_theme_slug FROM logic_entities WHERE symbol = ?",
                    (sym,),
                ).fetchone()
                if ent_row is not None:
                    entity_id = str(ent_row["id"])
                    if not theme_slug and ent_row["primary_theme_slug"]:
                        theme_slug = str(ent_row["primary_theme_slug"])

            if theme_slug:
                t_ok = conn.execute(
                    "SELECT 1 FROM logic_themes WHERE slug = ?", (theme_slug,)
                ).fetchone()
                if not t_ok:
                    theme_slug = None

            if claim_id and (
                claim_id.startswith("asset_")
                or conn.execute("SELECT 1 FROM protected_claims WHERE id=?", (claim_id,)).fetchone()
            ):
                adjudication.deny()
            if claim_id and not source_id:
                c_row = conn.execute(
                    "SELECT source_id FROM ordinary_claims WHERE id = ?", (claim_id,)
                ).fetchone()
                if c_row and c_row["source_id"]:
                    source_id = str(c_row["source_id"])

            existing = conn.execute(
                "SELECT * FROM logic_journal_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            if source_id and (
                source_id.startswith("asset_")
                or conn.execute(
                    "SELECT 1 FROM protected_sources WHERE id=?", (source_id,)
                ).fetchone()
            ):
                adjudication.deny()
            if (
                existing
                and not conn.execute(
                    "SELECT 1 FROM ordinary_links WHERE entry_id=?", (entry_id,)
                ).fetchone()
            ):
                adjudication.deny()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO logic_journal_links (
                        entry_id, symbol, theme_slug, entity_id, claim_id, source_id,
                        stock_return_pct, sector_beta_pct, alpha_return_pct,
                        computed_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry_id,
                        sym,
                        theme_slug,
                        entity_id,
                        claim_id,
                        source_id,
                        stock_ret,
                        sector_beta,
                        alpha_ret,
                        computed_at,
                        now,
                        now,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE logic_journal_links
                    SET symbol = ?,
                        theme_slug = ?,
                        entity_id = ?,
                        claim_id = ?,
                        source_id = ?,
                        stock_return_pct = COALESCE(?, stock_return_pct),
                        sector_beta_pct = COALESCE(?, sector_beta_pct),
                        alpha_return_pct = COALESCE(?, alpha_return_pct),
                        computed_at = COALESCE(?, computed_at),
                        updated_at = ?
                    WHERE entry_id = ?
                    """,
                    (
                        sym,
                        theme_slug if theme_slug is not None else existing["theme_slug"],
                        entity_id if entity_id is not None else existing["entity_id"],
                        claim_id if claim_id is not None else existing["claim_id"],
                        source_id if source_id is not None else existing["source_id"],
                        stock_ret,
                        sector_beta,
                        alpha_ret,
                        computed_at,
                        now,
                        entry_id,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM logic_journal_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            return self._serialize_journal_link(row)

    def list_journal_links(
        self,
        *,
        symbol: str | None = None,
        entity_id: str | None = None,
        theme_slug: str | None = None,
        entry_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        with self.read_conn() as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if symbol:
                clauses.append("symbol = ?")
                params.append(normalize_logic_symbol(symbol))
            if entity_id:
                clauses.append("entity_id = ?")
                params.append(entity_id)
            if theme_slug:
                clauses.append("theme_slug = ?")
                params.append(theme_slug)
            if entry_ids is not None:
                if not entry_ids:
                    return []
                placeholders = ",".join("?" for _ in entry_ids)
                clauses.append(f"entry_id IN ({placeholders})")
                params.extend(entry_ids)
            rows = conn.execute(
                f"SELECT * FROM ordinary_links WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            return [self._serialize_journal_link(r) for r in rows]

    def update_journal_link_attribution(
        self,
        entry_id: str,
        *,
        stock_return_pct: float | None,
        sector_beta_pct: float | None,
        alpha_return_pct: float | None,
        computed_at: str | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        ts = computed_at or now
        with self.write_tx() as conn:
            row = conn.execute(
                "SELECT entry_id FROM ordinary_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                """
                UPDATE logic_journal_links
                SET stock_return_pct = ?,
                    sector_beta_pct = ?,
                    alpha_return_pct = ?,
                    computed_at = ?,
                    updated_at = ?
                WHERE entry_id = ?
                """,
                (stock_return_pct, sector_beta_pct, alpha_return_pct, ts, now, entry_id),
            )
            updated = conn.execute(
                "SELECT * FROM logic_journal_links WHERE entry_id = ?", (entry_id,)
            ).fetchone()
            return self._serialize_journal_link(updated)

    def update_source_credit_metrics(
        self,
        source_id: str,
        *,
        avg_alpha_60d_pct: float | None = None,
        claims_supported: int | None = None,
        claims_refuted: int | None = None,
    ) -> None:
        now = utc_now_iso()
        with self.write_tx() as conn:
            set_clauses = ["avg_alpha_60d_pct = ?", "updated_at = ?"]
            params: list[Any] = [avg_alpha_60d_pct, now]
            if claims_supported is not None:
                set_clauses.append("claims_supported = ?")
                params.append(max(0, int(claims_supported)))
            if claims_refuted is not None:
                set_clauses.append("claims_refuted = ?")
                params.append(max(0, int(claims_refuted)))
            params.append(source_id)
            conn.execute(
                f"UPDATE logic_source_credits SET {', '.join(set_clauses)} WHERE id = ?",
                params,
            )
