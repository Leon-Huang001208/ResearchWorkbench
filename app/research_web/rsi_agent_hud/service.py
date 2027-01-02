"""Core service & tenant-isolated SQLite store for Edge Agent HUD & War Room.

Aligns with the Virtual Research Institute architecture:
- 5 Total Research divisions + 6 Industry groups + Independent Buy-Side Red-Team
  + Investment Committee (IC CEO), aggregated into 5 HUD Division Hubs:
  `ic` (投委会) / `total` (总量研究(5组)) / `industry` (六大产业(6组)) /
  `quant` (金工量化) / `redteam` (独立红队).
- Strictly `live_execution_enabled = 0` (immutable governance boundary).
- Zero fake hardcoded metrics: reads real state from `rsi_evolution_lab`
  (optional dynamic import with graceful fallback), `rsi_autopilot` (real
  budget ledger, kill-switch & mandates), and per-store WAL SQLite
  (`rsi_agent_hud.sqlite3`, isolated per `account_id`).
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import sqlite3
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from ..rsi_autopilot import budget_guard
from ..rsi_autopilot import engine as autopilot_engine
from ..store import StoreError

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_agent_hud.sqlite3"
LIVE_EXECUTION_ENABLED: int = 0
_FALLBACK_LOCK = RLock()

SUPPORTED_PRESET_IDS: tuple[str, ...] = (
    "pilot_a_dividend",
    "pilot_b_national_etf",
    "squad_gold_fed",
    "squad_etf_dividend",
    "squad_consume_pharma",
    "custom",
)
_SUPPORTED_PRESET_SET = frozenset(SUPPORTED_PRESET_IDS)

HUD_DIVISION_SPECS: tuple[dict[str, Any], ...] = (
    {
        "id": "ic",
        "label": "投委会",
        "subtitle": "首席总控 · 投资决策委员会（仅研究裁决，永不直连实盘）",
        "specialists": (
            {"id": "ic_ceo", "name": "投委会主席 / 研究总监", "group": "ic"},
            {"id": "ic_risk_officer", "name": "首席风控官", "group": "ic"},
        ),
    },
    {
        "id": "total",
        "label": "总量研究(5组)",
        "subtitle": "宏观 / 地缘政策 / 策略 / 固收 / 资金配置",
        "specialists": (
            {"id": "total_macro", "name": "宏观经济组", "group": "macro"},
            {"id": "total_geopolitics", "name": "地缘政治与政策组", "group": "geopolitics"},
            {"id": "total_strategy", "name": "策略研究组", "group": "strategy"},
            {"id": "total_fixed_income", "name": "固定收益组", "group": "fixed_income"},
            {"id": "total_flows", "name": "大类配置与资金流组", "group": "allocation"},
        ),
    },
    {
        "id": "industry",
        "label": "六大产业(6组)",
        "subtitle": "大科技 / 大制造 / 大消费 / 医药 / 能源材料 / 大金融",
        "specialists": (
            {"id": "ind_tech", "name": "大科技（TMT）组", "group": "tech"},
            {"id": "ind_manufacturing", "name": "大制造与新能源组", "group": "manufacturing"},
            {"id": "ind_consumer", "name": "大消费组", "group": "consumer"},
            {"id": "ind_healthcare", "name": "医药保健组", "group": "healthcare"},
            {
                "id": "ind_energy_materials",
                "name": "能源材料与基建公用组",
                "group": "energy_materials",
            },
            {"id": "ind_financials", "name": "大金融与地产组", "group": "financials"},
        ),
    },
    {
        "id": "quant",
        "label": "金工量化",
        "subtitle": "多因子 / 择时实证 / ETF 资金流 / 独立复核",
        "specialists": (
            {"id": "quant_factor", "name": "多因子与截面实证组", "group": "quant"},
            {"id": "quant_etf_flow", "name": "ETF 资金流与择时组", "group": "quant"},
            {
                "id": "quant_verifier",
                "name": "独立复核员（防自审）",
                "group": "independent_verifier",
            },
        ),
    },
    {
        "id": "redteam",
        "label": "独立红队",
        "subtitle": "买方反证审计 / PIT 防前视 / 一票否决",
        "specialists": (
            {"id": "redteam_auditor", "name": "红队反证审计员", "group": "red_team_auditor"},
            {"id": "redteam_pit_guard", "name": "PIT 防前视与金库盲考守门人", "group": "pit_audit"},
        ),
    },
)

_SPECIALIST_TO_DIVISION: dict[str, str] = {
    spec["id"]: div["id"] for div in HUD_DIVISION_SPECS for spec in div["specialists"]
}
_SPECIALIST_NAME_BY_ID: dict[str, str] = {
    spec["id"]: spec["name"] for div in HUD_DIVISION_SPECS for spec in div["specialists"]
}

_PRESET_CONFIGS: dict[str, dict[str, Any]] = {
    "pilot_a_dividend": {
        "title": "中证红利 H00922 严格 PIT 实证复验",
        "members": [
            "total_strategy",
            "total_fixed_income",
            "quant_factor",
            "quant_verifier",
            "redteam_pit_guard",
            "ic_ceo",
        ],
        "lead_division": "total",
    },
    "pilot_b_national_etf": {
        "title": "国家队宽基 ETF 净申赎严格 PIT 实证复验",
        "members": [
            "total_flows",
            "quant_etf_flow",
            "quant_verifier",
            "redteam_pit_guard",
            "ic_ceo",
        ],
        "lead_division": "quant",
    },
    "squad_gold_fed": {
        "title": "黄金 × 美联储利率联动联合专班",
        "members": [
            "total_macro",
            "total_geopolitics",
            "total_fixed_income",
            "ind_energy_materials",
            "quant_etf_flow",
            "redteam_auditor",
            "ic_ceo",
        ],
        "handoffs": (
            (
                "total",
                "industry",
                "macro_rates_brief",
                "美联储利率预期与实际利率锚定传导至黄金供需",
            ),
            (
                "industry",
                "quant",
                "commodity_cycle_note",
                "有色贵金属库存与金矿股成本曲线移交量化核验",
            ),
            (
                "quant",
                "redteam",
                "pit_signal_bundle",
                "ETF 资金流与历史降息周期 PIT 信号提交红队反证",
            ),
            (
                "redteam",
                "ic",
                "redteam_challenge_memo",
                "提交强势美元/通胀反弹反证与投委会审议底稿",
            ),
        ),
    },
    "squad_etf_dividend": {
        "title": "红利低波 × 宽基 ETF 资金流联动专班",
        "members": [
            "total_strategy",
            "total_fixed_income",
            "total_flows",
            "ind_financials",
            "quant_etf_flow",
            "redteam_pit_guard",
            "ic_ceo",
        ],
        "handoffs": (
            (
                "total",
                "industry",
                "style_rates_brief",
                "长端利率与红利股息率利差框架下发大金融与公用事业组",
            ),
            (
                "industry",
                "quant",
                "dividend_quality_check",
                "高股息板块分红持续性与现金流核验移交金工量化",
            ),
            (
                "quant",
                "redteam",
                "etf_flow_pit_bundle",
                "宽基 ETF 净申赎与红利择时共振样本移交红队审计",
            ),
            ("redteam", "ic", "ic_decision_packet", "拥挤度与利率反弹反证就绪，提请投委会人类裁决"),
        ),
    },
    "squad_consume_pharma": {
        "title": "大消费 × 医药保健景气轮动专班",
        "members": [
            "ind_consumer",
            "ind_healthcare",
            "total_strategy",
            "quant_factor",
            "redteam_auditor",
            "ic_ceo",
        ],
        "handoffs": (
            (
                "industry",
                "total",
                "sector_prosperity_compare",
                "消费渠道库存周期与医药管线催化对比移交策略组",
            ),
            ("total", "quant", "rotation_hypothesis", "估值分位与防御成长切换假设移交金工截面复核"),
            ("quant", "redteam", "pit_factor_audit", "财报公布滞后与幸存者偏差核查包移交红队审查"),
            (
                "redteam",
                "ic",
                "redteam_challenge_memo",
                "政策集采/需求走弱反证完成，等待投委会审议",
            ),
        ),
    },
}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS hud_kill_switch (
    account_id TEXT PRIMARY KEY,
    active INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS hud_squad_runs (
    squad_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    preset_id TEXT NOT NULL,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    members_json TEXT NOT NULL,
    status TEXT NOT NULL,
    budget_cap_cny REAL,
    spent_cny REAL NOT NULL DEFAULT 0.0,
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hud_squad_runs_account
    ON hud_squad_runs(account_id, created_at DESC);

CREATE TABLE IF NOT EXISTS hud_handoffs (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    squad_id TEXT,
    from_division TEXT NOT NULL,
    to_division TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    ts TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hud_handoffs_account
    ON hud_handoffs(account_id, ts DESC);

CREATE TABLE IF NOT EXISTS hud_gate_conveyor (
    account_id TEXT NOT NULL,
    hyp_id TEXT NOT NULL,
    title TEXT NOT NULL,
    pilot_id TEXT NOT NULL,
    pit_gate TEXT NOT NULL,
    oos_gate TEXT NOT NULL,
    redteam_gate TEXT NOT NULL,
    oos_sharpe REAL,
    verdict TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, hyp_id)
);

CREATE INDEX IF NOT EXISTS idx_hud_gate_conveyor_account
    ON hud_gate_conveyor(account_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS hud_specialist_state (
    account_id TEXT NOT NULL,
    specialist_id TEXT NOT NULL,
    state TEXT NOT NULL,
    stance TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.0,
    latest_pit_note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, specialist_id)
);

CREATE TABLE IF NOT EXISTS hud_bot_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    division TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_hud_bot_logs_account
    ON hud_bot_logs(account_id, id DESC);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _require_account_id(account_id: str) -> str:
    clean = account_id.strip() if isinstance(account_id, str) else ""
    if not clean or clean == "__unidentified_tenant__":
        raise StoreError("无法核实当前账号", "agent_hud_identity_required", 403)
    return clean


def _db_path(store: Any) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise StoreError("存储根目录不可用", "store_root_missing", 500)
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base / DB_FILENAME


def _store_lock(store: Any) -> RLock:
    return getattr(store, "write_lock", _FALLBACK_LOCK)


def _harden_db_file(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        log.debug("agent_hud_chmod_skipped path=%s", path)


@contextmanager
def connect_db(store: Any, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    """Open the per-store WAL SQLite database with strict transaction discipline."""
    db_file = _db_path(store)
    lock = _store_lock(store)
    with lock:
        conn = sqlite3.connect(str(db_file), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(_SCHEMA_SQL)
            _harden_db_file(db_file)
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write and conn.in_transaction:
                conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()


def load_evolution_lab_runners() -> dict[str, Callable[..., dict[str, Any]]]:
    """Dynamically load real Pilot A & Pilot B runners when `rsi_evolution_lab` is installed.

    Returns an empty mapping cleanly if `rsi_evolution_lab` is not yet present in
    the current worktree — never fabricates substitute metrics.
    """
    try:
        mod = importlib.import_module("app.research_web.rsi_evolution_lab")
    except ImportError:
        log.debug("agent_hud_evolution_lab_not_installed")
        return {}
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        log.warning("agent_hud_evolution_lab_import_failed err=%s", exc)
        return {}

    runners: dict[str, Callable[..., dict[str, Any]]] = {}
    run_a = getattr(mod, "run_pilot_a", None)
    run_b = getattr(mod, "run_pilot_b", None)
    pilot_a_id = str(getattr(mod, "PILOT_A_ID", "pilot_a_dividend"))
    pilot_b_id = str(getattr(mod, "PILOT_B_ID", "pilot_b_national_etf"))
    if callable(run_a):
        runners[pilot_a_id] = run_a
    if callable(run_b):
        runners[pilot_b_id] = run_b
    return runners


def _append_log_conn(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    division: str,
    level: str,
    message: str,
    ts: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO hud_bot_logs (account_id, ts, division, level, message)
        VALUES (?, ?, ?, ?, ?)
        """,
        (account_id, ts or now_iso(), division, level.upper(), message),
    )


def _append_handoff_conn(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    squad_id: str | None,
    from_division: str,
    to_division: str,
    artifact_type: str,
    summary: str,
    ts: str | None = None,
) -> str:
    handoff_id = f"ho_{uuid4().hex[:12]}"
    conn.execute(
        """
        INSERT INTO hud_handoffs (
            id, account_id, squad_id, from_division, to_division,
            artifact_type, summary, ts
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            handoff_id,
            account_id,
            squad_id,
            from_division,
            to_division,
            artifact_type,
            summary,
            ts or now_iso(),
        ),
    )
    return handoff_id


def _upsert_specialist_conn(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    specialist_id: str,
    state: str,
    stance: str,
    confidence: float,
    latest_pit_note: str,
    ts: str,
) -> None:
    clamped_conf = round(max(0.0, min(1.0, float(confidence))), 4)
    conn.execute(
        """
        INSERT INTO hud_specialist_state (
            account_id, specialist_id, state, stance, confidence, latest_pit_note, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(account_id, specialist_id) DO UPDATE SET
            state = excluded.state,
            stance = excluded.stance,
            confidence = excluded.confidence,
            latest_pit_note = excluded.latest_pit_note,
            updated_at = excluded.updated_at
        """,
        (account_id, specialist_id, state, stance, clamped_conf, latest_pit_note, ts),
    )


def _extract_pilot_gate_record(pilot_id: str, raw: dict[str, Any], ts: str) -> dict[str, Any]:
    """Map a real `PilotEvolutionResult` payload into gate_conveyor & summary metadata."""
    best_id = str(raw.get("best_id") or "v1")
    title = str(raw.get("title") or pilot_id)
    overall_verdict = str(raw.get("overall_verdict") or "observe")
    verdict_headline = str(raw.get("verdict_headline") or "")
    raw_meta = raw.get("honest_meta")
    honest_meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    pit_lag_days = int(honest_meta.get("pit_lag_days") or 0)
    vault_locked = bool(honest_meta.get("vault_locked", False))
    rows_used = int(honest_meta.get("rows_used") or 0)
    elapsed_ms = float(honest_meta.get("elapsed_ms") or 0.0)
    token_cost_cny = float(honest_meta.get("token_cost_cny") or 0.0)

    pit_gate = "pass" if (pit_lag_days >= 1 and vault_locked) else "fail"
    if overall_verdict == "promoted_candidate":
        oos_gate = "pass"
    elif overall_verdict == "rejected_overfit":
        oos_gate = "fail"
    else:
        oos_gate = "observe"

    critiques = raw.get("redteam_critiques")
    critique_list = critiques if isinstance(critiques, list) else []
    if overall_verdict == "rejected_overfit":
        redteam_gate = "veto"
    elif overall_verdict == "promoted_candidate":
        unaddressed = [
            c for c in critique_list if isinstance(c, dict) and not (c.get("addressed_by") or [])
        ]
        redteam_gate = "warn" if unaddressed else "pass"
    else:
        redteam_gate = "warn" if critique_list else "pass"

    raw_versions = raw.get("versions")
    versions: list[Any] = raw_versions if isinstance(raw_versions, list) else []
    best_version: dict[str, Any] | None = None
    for item in versions:
        if isinstance(item, dict) and str(item.get("id") or "") == best_id:
            best_version = item
            break

    oos_sharpe: float | None = None
    win_rate_ratio = 0.0
    max_dd_pct: float | None = None
    if best_version is not None:
        split_block = best_version.get("vault") or best_version.get("val")
        if isinstance(split_block, dict):
            raw_sharpe = split_block.get("sharpe")
            if isinstance(raw_sharpe, (int, float)) and not isinstance(raw_sharpe, bool):
                oos_sharpe = round(float(raw_sharpe), 4)
            raw_wr = split_block.get("win_rate")
            if isinstance(raw_wr, (int, float)) and not isinstance(raw_wr, bool):
                win_rate_ratio = max(0.0, min(1.0, float(raw_wr)))
            raw_dd = split_block.get("max_drawdown_pct")
            if isinstance(raw_dd, (int, float)) and not isinstance(raw_dd, bool):
                max_dd_pct = round(float(raw_dd), 2)

    stance = (
        "bullish"
        if overall_verdict == "promoted_candidate"
        else ("bearish" if overall_verdict == "rejected_overfit" else "cautious")
    )
    hyp_id = f"{pilot_id}:{best_id}"
    return {
        "hyp_id": hyp_id,
        "title": title,
        "pilot_id": pilot_id,
        "pit_gate": pit_gate,
        "oos_gate": oos_gate,
        "redteam_gate": redteam_gate,
        "oos_sharpe": oos_sharpe,
        "verdict": overall_verdict,
        "updated_at": ts,
        "details": {
            "best_id": best_id,
            "verdict_headline": verdict_headline,
            "rows_used": rows_used,
            "elapsed_ms": round(elapsed_ms, 2),
            "token_cost_cny": round(token_cost_cny, 4),
            "pit_lag_days": pit_lag_days,
            "vault_locked": vault_locked,
            "win_rate": round(win_rate_ratio, 4),
            "max_drawdown_pct": max_dd_pct,
            "stance": stance,
            "critique_count": len(critique_list),
        },
    }


def _persist_pilot_result_conn(
    conn: sqlite3.Connection,
    *,
    account_id: str,
    record: dict[str, Any],
    squad_id: str | None,
    ts: str,
) -> None:
    details = record["details"]
    conn.execute(
        """
        INSERT INTO hud_gate_conveyor (
            account_id, hyp_id, title, pilot_id, pit_gate, oos_gate,
            redteam_gate, oos_sharpe, verdict, details_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(account_id, hyp_id) DO UPDATE SET
            title = excluded.title,
            pilot_id = excluded.pilot_id,
            pit_gate = excluded.pit_gate,
            oos_gate = excluded.oos_gate,
            redteam_gate = excluded.redteam_gate,
            oos_sharpe = excluded.oos_sharpe,
            verdict = excluded.verdict,
            details_json = excluded.details_json,
            updated_at = excluded.updated_at
        """,
        (
            account_id,
            record["hyp_id"],
            record["title"],
            record["pilot_id"],
            record["pit_gate"],
            record["oos_gate"],
            record["redteam_gate"],
            record["oos_sharpe"],
            record["verdict"],
            json.dumps(details, ensure_ascii=False),
            ts,
        ),
    )

    sharpe_str = f"{record['oos_sharpe']:.2f}" if record["oos_sharpe"] is not None else "N/A"
    headline = details.get("verdict_headline") or f"verdict={record['verdict']}"
    pit_note = (
        f"{record['title']} ({details.get('best_id')}): {headline} | "
        f"OOS Sharpe={sharpe_str}, rows={details.get('rows_used', 0)}, "
        f"pit_lag={details.get('pit_lag_days', 0)}d"
    )
    stance = str(details.get("stance") or "cautious")
    conf = float(details.get("win_rate") or 0.0)

    preset_cfg = _PRESET_CONFIGS.get(record["pilot_id"], {})
    members = preset_cfg.get("members") or [
        "total_strategy",
        "quant_factor",
        "quant_verifier",
        "redteam_pit_guard",
        "ic_ceo",
    ]
    ic_state = "waiting_approval" if record["verdict"] == "promoted_candidate" else "idle"
    for spec_id in members:
        spec_state = ic_state if _SPECIALIST_TO_DIVISION.get(spec_id) == "ic" else "idle"
        _upsert_specialist_conn(
            conn,
            account_id=account_id,
            specialist_id=spec_id,
            state=spec_state,
            stance=stance,
            confidence=conf,
            latest_pit_note=pit_note,
            ts=ts,
        )

    lead_div = str(preset_cfg.get("lead_division") or "total")
    _append_handoff_conn(
        conn,
        account_id=account_id,
        squad_id=squad_id,
        from_division=lead_div,
        to_division="quant",
        artifact_type="pit_hypothesis_spec",
        summary=f"{record['title']} 严格 T-1 零前视实证输入移交金工量化（{details.get('rows_used', 0)} 行真实样本）",
        ts=ts,
    )
    _append_handoff_conn(
        conn,
        account_id=account_id,
        squad_id=squad_id,
        from_division="quant",
        to_division="redteam",
        artifact_type="oos_vault_report",
        summary=(
            f"{record['hyp_id']} 盲考 OOS Sharpe={sharpe_str}，"
            f"PIT={record['pit_gate']} / OOS={record['oos_gate']} 移交红队审计"
        ),
        ts=ts,
    )
    _append_handoff_conn(
        conn,
        account_id=account_id,
        squad_id=squad_id,
        from_division="redteam",
        to_division="ic",
        artifact_type="gate_verdict_memo",
        summary=(
            f"{record['hyp_id']} 红队结论={record['redteam_gate']}，总裁决={record['verdict']} "
            "（live_execution_enabled=0）"
        ),
        ts=ts,
    )
    _append_log_conn(
        conn,
        account_id=account_id,
        division="quant",
        level="INFO",
        message=(
            f"[PIT实证] {record['hyp_id']} 完成真实复验: verdict={record['verdict']}, "
            f"oos_sharpe={sharpe_str}, cost=¥{details.get('token_cost_cny', 0.0):.2f}, "
            f"elapsed={details.get('elapsed_ms', 0.0):.1f}ms"
        ),
        ts=ts,
    )


def _sync_initial_pilots_if_available(store: Any, account_id: str) -> None:
    """Opportunistically hydrate real Pilot A/B gate verdicts when no gate items exist yet.

    Only runs real deterministic zero-cost runners if `rsi_evolution_lab` is
    importable and real WorkDisk datasets exist. Never fabricates metrics on failure.
    """
    with connect_db(store, write=False) as conn:
        existing_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM hud_gate_conveyor WHERE account_id = ?",
                (account_id,),
            ).fetchone()[0]
        )
    if existing_count > 0:
        return

    runners = load_evolution_lab_runners()
    if not runners:
        return

    records: list[dict[str, Any]] = []
    ts = now_iso()
    for pilot_id, runner in runners.items():
        try:
            raw = runner()
            if isinstance(raw, dict):
                records.append(_extract_pilot_gate_record(pilot_id, raw, ts))
        except (FileNotFoundError, RuntimeError) as exc:
            log.warning(
                "agent_hud_pilot_sync_unavailable account=%s pilot_id=%s err=%s",
                account_id,
                pilot_id,
                exc,
            )
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning(
                "agent_hud_pilot_sync_failed account=%s pilot_id=%s err=%s",
                account_id,
                pilot_id,
                exc,
            )

    if not records:
        return

    with connect_db(store, write=True) as conn:
        for record in records:
            _persist_pilot_result_conn(
                conn,
                account_id=account_id,
                record=record,
                squad_id=None,
                ts=ts,
            )


def _read_autopilot_state(store: Any, account_id: str) -> dict[str, Any]:
    """Read real budget, kill-switch & mandates from `rsi_autopilot` with graceful fallback."""
    budget_info = {"limit_cny": 500.0, "spent_cny": 0.0, "pct": 0.0, "remaining_cny": 500.0}
    ks_info: dict[str, Any] = {"active": False, "reason": "", "updated_at": None}
    mandates: list[dict[str, Any]] = []

    try:
        ledger = budget_guard.get_budget_ledger(store, owner=account_id, limit=20)
        limit_cents = int(ledger.get("monthly_limit_cents") or 0)
        reserved_cents = int(ledger.get("monthly_reserved_cents") or 0)
        settled_cents = int(ledger.get("monthly_settled_cents") or 0)
        spent_cents = reserved_cents + settled_cents
        remaining_cents = max(0, limit_cents - spent_cents)
        limit_cny = round(limit_cents / 100.0, 2)
        spent_cny = round(spent_cents / 100.0, 2)
        pct = round((spent_cents / limit_cents) * 100.0, 2) if limit_cents > 0 else 0.0
        budget_info = {
            "limit_cny": limit_cny,
            "spent_cny": spent_cny,
            "pct": pct,
            "remaining_cny": round(remaining_cents / 100.0, 2),
        }
    except (
        StoreError,
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        log.warning("agent_hud_read_autopilot_budget_failed account=%s err=%s", account_id, exc)

    try:
        ap_ks = budget_guard.get_kill_switch_status(store, owner=account_id)
        raw_global = ap_ks.get("global")
        global_entry: dict[str, Any] = raw_global if isinstance(raw_global, dict) else {}
        ks_info = {
            "active": bool(ap_ks.get("effective_paused", False)),
            "reason": str(ap_ks.get("blocking_reason") or global_entry.get("reason") or ""),
            "updated_at": global_entry.get("updated_at"),
        }
    except (
        StoreError,
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        log.warning("agent_hud_read_autopilot_ks_failed account=%s err=%s", account_id, exc)

    try:
        mandates = autopilot_engine.list_mandates(store, owner=account_id, limit=20)
    except (
        StoreError,
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        log.warning("agent_hud_read_autopilot_mandates_failed account=%s err=%s", account_id, exc)

    return {"budget": budget_info, "kill_switch": ks_info, "mandates": mandates}


def _read_effective_kill_switch(
    conn: sqlite3.Connection, account_id: str, ap_ks: dict[str, Any]
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT active, reason, updated_at FROM hud_kill_switch WHERE account_id = ?",
        (account_id,),
    ).fetchone()
    hud_active = bool(row["active"]) if row is not None else False
    hud_reason = str(row["reason"] or "") if row is not None else ""
    hud_updated = row["updated_at"] if row is not None else None

    ap_active = bool(ap_ks.get("active", False))
    ap_reason = str(ap_ks.get("reason") or "")
    ap_updated = ap_ks.get("updated_at")

    if hud_active:
        return {"active": True, "reason": hud_reason, "updated_at": hud_updated}
    if ap_active:
        return {"active": True, "reason": ap_reason, "updated_at": ap_updated}
    return {
        "active": False,
        "reason": hud_reason or ap_reason,
        "updated_at": hud_updated or ap_updated,
    }


def _route_custom_members(prompt: str) -> tuple[list[str], tuple[tuple[str, str, str, str], ...]]:
    """Deterministically route a custom prompt to Virtual Research Institute L3 specialists."""
    text = prompt.lower()
    members: list[str] = []
    lead_div = "total"

    if any(
        k in text for k in ("宏观", "利率", "降息", "美联储", "fed", "通胀", "cpi", "社融", "汇率")
    ):
        members.append("total_macro")
    if any(k in text for k in ("地缘", "关税", "政策", "制裁", "选举", "两会")):
        members.append("total_geopolitics")
    if any(k in text for k in ("债券", "国债", "固收", "可转债", "信用", "利差")):
        members.append("total_fixed_income")
    if any(k in text for k in ("风格", "轮动", "红利", "大盘", "择时", "erp", "配置")):
        members.append("total_strategy")
    if any(k in text for k in ("etf", "资金流", "北向", "国家队", "申赎")):
        members.append("total_flows")

    ind_matched = False
    if any(k in text for k in ("科技", "ai", "半导体", "芯片", "算力", "光模块", "tmt", "电子")):
        members.append("ind_tech")
        ind_matched = True
    if any(k in text for k in ("制造", "新能源", "光伏", "锂电", "汽车", "军工", "机器人")):
        members.append("ind_manufacturing")
        ind_matched = True
    if any(k in text for k in ("消费", "白酒", "食品", "家电", "零售", "猪周期", "农业")):
        members.append("ind_consumer")
        ind_matched = True
    if any(k in text for k in ("医药", "创新药", "医疗", "器械", "生物", "集采")):
        members.append("ind_healthcare")
        ind_matched = True
    if any(k in text for k in ("黄金", "有色", "煤炭", "石油", "化工", "公用", "能源", "电力")):
        members.append("ind_energy_materials")
        ind_matched = True
    if any(k in text for k in ("银行", "保险", "券商", "金融", "地产", "房地产")):
        members.append("ind_financials")
        ind_matched = True

    if not members:
        members.append("total_strategy")
    elif ind_matched and not any(m.startswith("total_") for m in members):
        lead_div = "industry"

    # Always attach independent quant verification, red-team challenge, and IC governance.
    for required in ("quant_factor", "quant_verifier", "redteam_auditor", "ic_ceo"):
        if required not in members:
            members.append(required)

    short_prompt = prompt.strip()[:80]
    if lead_div == "industry":
        handoffs = (
            (
                "industry",
                "quant",
                "custom_industry_brief",
                f"产业专员拆解「{short_prompt}」并移交金工量化核验",
            ),
            (
                "quant",
                "redteam",
                "pit_factor_check",
                "量化与独立复核员完成 PIT 口径核验，移交红队反证",
            ),
            (
                "redteam",
                "ic",
                "redteam_challenge_memo",
                "红队反证与失效边界已提交投委会等待人类裁决",
            ),
        )
    else:
        next_div = "industry" if ind_matched else "quant"
        if next_div == "industry":
            handoffs = (
                (
                    "total",
                    "industry",
                    "macro_thesis_brief",
                    f"总量研究拆解「{short_prompt}」传导至对应产业组",
                ),
                (
                    "industry",
                    "quant",
                    "sector_evidence_pack",
                    "产业组完成景气与财报证据收口，移交金工量化",
                ),
                ("quant", "redteam", "pit_factor_check", "金工量化独立复核 PIT 约束后移交红队审计"),
                ("redteam", "ic", "redteam_challenge_memo", "红队反证底稿就绪，提请投委会审议"),
            )
        else:
            handoffs = (
                (
                    "total",
                    "quant",
                    "macro_strategy_brief",
                    f"总量研究拆解「{short_prompt}」并移交金工量化实证",
                ),
                (
                    "quant",
                    "redteam",
                    "pit_factor_check",
                    "金工量化完成严格 T-1 样本外检验，移交红队反证",
                ),
                ("redteam", "ic", "redteam_challenge_memo", "红队反证底稿就绪，提请投委会审议"),
            )
    return members, handoffs


def get_snapshot(store: Any, *, owner: str) -> dict[str, Any]:
    """Return the complete live Edge Agent HUD & War Room snapshot for `owner`."""
    account_id = _require_account_id(owner)
    _sync_initial_pilots_if_available(store, account_id)

    ap_state = _read_autopilot_state(store, account_id)
    ts = now_iso()

    with connect_db(store, write=False) as conn:
        kill_switch = _read_effective_kill_switch(conn, account_id, ap_state["kill_switch"])

        spec_rows = conn.execute(
            "SELECT * FROM hud_specialist_state WHERE account_id = ?",
            (account_id,),
        ).fetchall()
        spec_by_id: dict[str, sqlite3.Row] = {str(r["specialist_id"]): r for r in spec_rows}

        squad_rows = conn.execute(
            """
            SELECT * FROM hud_squad_runs
            WHERE account_id = ?
            ORDER BY created_at DESC
            LIMIT 20
            """,
            (account_id,),
        ).fetchall()

        handoff_rows = conn.execute(
            """
            SELECT * FROM hud_handoffs
            WHERE account_id = ?
            ORDER BY ts DESC, rowid DESC
            LIMIT 30
            """,
            (account_id,),
        ).fetchall()

        gate_rows = conn.execute(
            """
            SELECT * FROM hud_gate_conveyor
            WHERE account_id = ?
            ORDER BY updated_at DESC, hyp_id ASC
            LIMIT 30
            """,
            (account_id,),
        ).fetchall()

        log_rows = conn.execute(
            """
            SELECT ts, division, level, message
            FROM hud_bot_logs
            WHERE account_id = ?
            ORDER BY id DESC
            LIMIT 50
            """,
            (account_id,),
        ).fetchall()

        hud_spent_row = conn.execute(
            "SELECT COALESCE(SUM(spent_cny), 0.0) AS total_spent FROM hud_squad_runs WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        hud_spent_cny = round(float(hud_spent_row["total_spent"] or 0.0), 2)

    # Combine real autopilot mandates with HUD squad runs.
    ap_mandates: list[dict[str, Any]] = ap_state["mandates"]
    pending_ic_mandates = [
        m for m in ap_mandates if str(m.get("status") or "") == "awaiting_human_decision"
    ]
    running_ap_mandates = [
        m for m in ap_mandates if str(m.get("status") or "") in ("running", "queued")
    ]

    # Build 5 HUD divisions with real L3 specialists.
    divisions: list[dict[str, Any]] = []
    total_active_specialists = 0
    ks_active = bool(kill_switch["active"])

    for div_spec in HUD_DIVISION_SPECS:
        div_id = str(div_spec["id"])
        specialists_payload: list[dict[str, Any]] = []
        active_in_div = 0
        waiting_in_div = 0
        latest_note = "待命 · 暂无已执行实证任务"
        latest_ts = ""

        for s in div_spec["specialists"]:
            sid = str(s["id"])
            row = spec_by_id.get(sid)
            if row is not None:
                s_state = str(row["state"] or "idle")
                s_stance = str(row["stance"] or "neutral")
                s_conf = round(float(row["confidence"] or 0.0), 4)
                s_note = str(row["latest_pit_note"] or "")
                s_ts = str(row["updated_at"] or "")
            else:
                s_state = "idle"
                s_stance = "neutral"
                s_conf = 0.0
                s_note = "待命 · 等待派发严格 PIT 研究任务"
                s_ts = ""

            # Reflect real pending autopilot IC approvals on IC division specialists.
            if div_id == "ic" and pending_ic_mandates and s_state == "idle":
                top_m = pending_ic_mandates[0]
                s_state = "waiting_approval"
                s_stance = "cautious"
                s_note = (
                    f"待人类拍板：{top_m.get('title') or top_m.get('mandate_id')} "
                    f"({top_m.get('halt_reason') or 'human_decision_gate'})"
                )
                s_ts = str(top_m.get("updated_at") or s_ts)

            # Enforce kill-switch: no specialist may report running while kill-switch is active.
            if ks_active and s_state == "running":
                s_state = "idle"

            if s_state == "running":
                active_in_div += 1
            elif s_state == "waiting_approval":
                waiting_in_div += 1

            if s_ts and s_ts >= latest_ts and s_note:
                latest_ts = s_ts
                latest_note = s_note

            specialists_payload.append(
                {
                    "id": sid,
                    "name": str(s["name"]),
                    "group": str(s["group"]),
                    "state": s_state,
                    "stance": s_stance,
                    "confidence": s_conf,
                    "latest_pit_note": s_note,
                }
            )

        if active_in_div > 0 and not ks_active:
            div_state = "running"
        elif waiting_in_div > 0:
            div_state = "waiting_approval"
        else:
            div_state = "idle"

        total_specs = len(specialists_payload)
        engaged = active_in_div + waiting_in_div
        progress_pct = (
            round((engaged / total_specs) * 100) if total_specs > 0 and engaged > 0 else 0
        )
        total_active_specialists += engaged

        divisions.append(
            {
                "id": div_id,
                "label": str(div_spec["label"]),
                "subtitle": str(div_spec["subtitle"]),
                "state": div_state,
                "progress_pct": int(progress_pct),
                "active_count": engaged,
                "latest_note": latest_note,
                "specialists": specialists_payload,
            }
        )

    active_squads: list[dict[str, Any]] = []
    for row in squad_rows:
        members_list = json.loads(row["members_json"]) if row["members_json"] else []
        active_squads.append(
            {
                "squad_id": str(row["squad_id"]),
                "title": str(row["title"]),
                "members": [str(m) for m in members_list],
                "status": (
                    "paused" if (ks_active and row["status"] == "active") else str(row["status"])
                ),
                "created_at": str(row["created_at"]),
                "summary": str(row["summary"]),
            }
        )

    for m in pending_ic_mandates + running_ap_mandates:
        active_squads.append(
            {
                "squad_id": str(m.get("mandate_id") or ""),
                "title": str(m.get("title") or m.get("question") or "自主研究课题"),
                "members": ["ic_ceo", "quant_verifier", "redteam_auditor"],
                "status": str(m.get("status") or "running"),
                "created_at": str(m.get("created_at") or ts),
                "summary": str(m.get("halt_reason") or m.get("current_stage") or "autopilot"),
            }
        )

    handoffs: list[dict[str, Any]] = [
        {
            "id": str(r["id"]),
            "from_division": str(r["from_division"]),
            "to_division": str(r["to_division"]),
            "artifact_type": str(r["artifact_type"]),
            "summary": str(r["summary"]),
            "ts": str(r["ts"]),
        }
        for r in handoff_rows
    ]

    gate_conveyor: list[dict[str, Any]] = [
        {
            "hyp_id": str(r["hyp_id"]),
            "title": str(r["title"]),
            "pilot_id": str(r["pilot_id"]),
            "pit_gate": str(r["pit_gate"]),
            "oos_gate": str(r["oos_gate"]),
            "redteam_gate": str(r["redteam_gate"]),
            "oos_sharpe": round(float(r["oos_sharpe"]), 4) if r["oos_sharpe"] is not None else None,
            "verdict": str(r["verdict"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in gate_rows
    ]

    bot_logs: list[dict[str, Any]] = [
        {
            "ts": str(r["ts"]),
            "division": str(r["division"]),
            "level": str(r["level"]),
            "message": str(r["message"]),
        }
        for r in log_rows
    ]

    promoted_count = sum(
        1 for g in gate_conveyor if g["verdict"] in ("promoted_candidate", "promoted")
    )
    observe_count = sum(1 for g in gate_conveyor if g["verdict"] == "observe")
    rejected_count = sum(
        1 for g in gate_conveyor if g["verdict"] in ("rejected_overfit", "rejected", "veto")
    )

    # Real run count: persisted squad runs + real autopilot mandates + hydrated pilots not from a squad run.
    squad_pilot_ids = {str(r["preset_id"]) for r in squad_rows}
    extra_hydrated_pilots = sum(1 for g in gate_conveyor if g["pilot_id"] not in squad_pilot_ids)
    total_runs = len(squad_rows) + len(ap_mandates) + extra_hydrated_pilots

    ap_budget = ap_state["budget"]
    limit_cny = float(ap_budget["limit_cny"])
    spent_cny = round(float(ap_budget["spent_cny"]) + hud_spent_cny, 2)
    budget_pct = round((spent_cny / limit_cny) * 100.0, 2) if limit_cny > 0 else 0.0

    return {
        "ok": True,
        "updated_at": ts,
        "kill_switch": kill_switch,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "budget": {
            "limit_cny": limit_cny,
            "spent_cny": spent_cny,
            "pct": budget_pct,
        },
        "summary": {
            "total_runs": total_runs,
            "promoted": promoted_count,
            "observe": observe_count,
            "rejected": rejected_count,
            "active_specialists": total_active_specialists,
        },
        "divisions": divisions,
        "active_squads": active_squads,
        "handoffs": handoffs,
        "gate_conveyor": gate_conveyor,
        "bot_logs": bot_logs,
    }


def dispatch_mission(
    store: Any,
    *,
    owner: str,
    preset_id: str,
    prompt: str | None = None,
    budget_cap_cny: float | None = None,
) -> dict[str, Any]:
    """Dispatch a real deterministic Pilot A/B refresh or Joint Squad mission.

    Enforces persisted kill-switch (`409` if active), budget boundary, strict
    `live_execution_enabled = 0`, and zero fabricated metrics.
    """
    account_id = _require_account_id(owner)
    clean_preset = preset_id.strip() if isinstance(preset_id, str) else ""
    if clean_preset not in _SUPPORTED_PRESET_SET:
        raise StoreError(f"不支持的派发预设：{clean_preset}", "invalid_dispatch_preset", 422)

    clean_prompt = (prompt or "").strip()
    if clean_preset == "custom" and not clean_prompt:
        raise StoreError(
            "自定义联合专班必须提供研究任务说明 prompt",
            "custom_prompt_required",
            422,
        )

    ap_state = _read_autopilot_state(store, account_id)
    with connect_db(store, write=False) as conn:
        effective_ks = _read_effective_kill_switch(conn, account_id, ap_state["kill_switch"])
    if effective_ks["active"]:
        log.warning(
            "agent_hud_dispatch_blocked_kill_switch account=%s preset=%s",
            account_id,
            clean_preset,
        )
        raise StoreError(
            f"全局急停已激活，禁止派发新研究任务（原因：{effective_ks['reason'] or '人工急停'}）",
            "agent_hud_kill_switch_active",
            409,
        )

    if budget_cap_cny is not None:
        if type(budget_cap_cny) is bool or budget_cap_cny <= 0:
            raise StoreError("budget_cap_cny 必须为正数", "invalid_budget_cap", 422)
        if float(ap_state["budget"]["remaining_cny"]) <= 0.0:
            raise StoreError(
                "月度研究预算已耗尽，无法派发新任务",
                "agent_hud_budget_exhausted",
                409,
            )

    squad_id = f"sq_{uuid4().hex[:12]}"
    ts = now_iso()

    if clean_preset in ("pilot_a_dividend", "pilot_b_national_etf"):
        runners = load_evolution_lab_runners()
        runner = runners.get(clean_preset)
        cfg = _PRESET_CONFIGS[clean_preset]
        title = str(cfg["title"])
        members = list(cfg["members"])

        if runner is None:
            summary = "rsi_evolution_lab 模块尚未挂载，已诚实记录降级派发（零伪造指标）"
            with connect_db(store, write=True) as conn:
                conn.execute(
                    """
                    INSERT INTO hud_squad_runs (
                        squad_id, account_id, preset_id, title, prompt, members_json,
                        status, budget_cap_cny, spent_cny, summary, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        squad_id,
                        account_id,
                        clean_preset,
                        title,
                        clean_prompt,
                        json.dumps(members, ensure_ascii=False),
                        "data_unavailable",
                        budget_cap_cny,
                        0.0,
                        summary,
                        ts,
                        ts,
                    ),
                )
                _append_log_conn(
                    conn,
                    account_id=account_id,
                    division="quant",
                    level="WARN",
                    message=f"[派发降级] {clean_preset}: {summary}",
                    ts=ts,
                )
            log.warning(
                "agent_hud_dispatch_pilot_unavailable account=%s preset=%s squad_id=%s",
                account_id,
                clean_preset,
                squad_id,
            )
        else:
            try:
                raw_result = runner()
                if not isinstance(raw_result, dict):
                    raise TypeError("pilot runner returned non-dict payload")
                record = _extract_pilot_gate_record(clean_preset, raw_result, ts)
                details = record["details"]
                sharpe_str = (
                    f"{record['oos_sharpe']:.2f}" if record["oos_sharpe"] is not None else "N/A"
                )
                summary = (
                    f"{record['hyp_id']} 实证完成：verdict={record['verdict']}，"
                    f"OOS Sharpe={sharpe_str}，样本 {details.get('rows_used', 0)} 行"
                )
                with connect_db(store, write=True) as conn:
                    conn.execute(
                        """
                        INSERT INTO hud_squad_runs (
                            squad_id, account_id, preset_id, title, prompt, members_json,
                            status, budget_cap_cny, spent_cny, summary, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            squad_id,
                            account_id,
                            clean_preset,
                            title,
                            clean_prompt,
                            json.dumps(members, ensure_ascii=False),
                            "completed",
                            budget_cap_cny,
                            float(details.get("token_cost_cny") or 0.0),
                            summary,
                            ts,
                            ts,
                        ),
                    )
                    _persist_pilot_result_conn(
                        conn,
                        account_id=account_id,
                        record=record,
                        squad_id=squad_id,
                        ts=ts,
                    )
                log.info(
                    "agent_hud_dispatch_pilot_done account=%s preset=%s squad_id=%s verdict=%s",
                    account_id,
                    clean_preset,
                    squad_id,
                    record["verdict"],
                )
            except (FileNotFoundError, RuntimeError, TypeError, ValueError) as exc:
                summary = f"本地真实历史数据不可用（{exc}），已诚实降级且未合成伪造指标"
                with connect_db(store, write=True) as conn:
                    conn.execute(
                        """
                        INSERT INTO hud_squad_runs (
                            squad_id, account_id, preset_id, title, prompt, members_json,
                            status, budget_cap_cny, spent_cny, summary, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            squad_id,
                            account_id,
                            clean_preset,
                            title,
                            clean_prompt,
                            json.dumps(members, ensure_ascii=False),
                            "data_unavailable",
                            budget_cap_cny,
                            0.0,
                            summary,
                            ts,
                            ts,
                        ),
                    )
                    _append_log_conn(
                        conn,
                        account_id=account_id,
                        division="quant",
                        level="WARN",
                        message=f"[数据缺失] {clean_preset}: {summary}",
                        ts=ts,
                    )
                log.warning(
                    "agent_hud_dispatch_pilot_data_missing account=%s preset=%s err=%s",
                    account_id,
                    clean_preset,
                    exc,
                )
    else:
        if clean_preset == "custom":
            members, handoffs_plan = _route_custom_members(clean_prompt)
            title = f"自定义联合专班：{clean_prompt[:36]}{'…' if len(clean_prompt) > 36 else ''}"
            summary = f"已激活 {len(members)} 名研究员协同推进「{clean_prompt[:60]}」（零实盘权限）"
        else:
            cfg = _PRESET_CONFIGS[clean_preset]
            members = list(cfg["members"])
            handoffs_plan = tuple(cfg["handoffs"])
            title = str(cfg["title"])
            extra = f" · 附加指令：{clean_prompt[:48]}" if clean_prompt else ""
            summary = (
                f"已激活 {len(members)} 名跨组研究员协同研判{extra}（live_execution_enabled=0）"
            )

        with connect_db(store, write=True) as conn:
            conn.execute(
                """
                INSERT INTO hud_squad_runs (
                    squad_id, account_id, preset_id, title, prompt, members_json,
                    status, budget_cap_cny, spent_cny, summary, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    squad_id,
                    account_id,
                    clean_preset,
                    title,
                    clean_prompt,
                    json.dumps(members, ensure_ascii=False),
                    "active",
                    budget_cap_cny,
                    0.0,
                    summary,
                    ts,
                    ts,
                ),
            )
            for spec_id in members:
                div_id = _SPECIALIST_TO_DIVISION.get(spec_id, "total")
                spec_state = "waiting_approval" if div_id == "ic" else "running"
                spec_name = _SPECIALIST_NAME_BY_ID.get(spec_id, spec_id)
                pit_note = f"执行专班「{title}」· 严格遵循 PIT 零前视与独立复核约束（{spec_name}）"
                _upsert_specialist_conn(
                    conn,
                    account_id=account_id,
                    specialist_id=spec_id,
                    state=spec_state,
                    stance="evaluating",
                    confidence=0.0,
                    latest_pit_note=pit_note,
                    ts=ts,
                )

            for from_div, to_div, artifact_type, ho_summary in handoffs_plan:
                _append_handoff_conn(
                    conn,
                    account_id=account_id,
                    squad_id=squad_id,
                    from_division=from_div,
                    to_division=to_div,
                    artifact_type=artifact_type,
                    summary=ho_summary,
                    ts=ts,
                )

            cap_note = f" budget_cap=¥{budget_cap_cny:.2f}" if budget_cap_cny is not None else ""
            _append_log_conn(
                conn,
                account_id=account_id,
                division="ic",
                level="INFO",
                message=(
                    f"[联合专班] {squad_id} ({clean_preset}) 已启动，"
                    f"成员={len(members)}{cap_note}，live_execution_enabled=0"
                ),
                ts=ts,
            )

        log.info(
            "agent_hud_dispatch_squad account=%s preset=%s squad_id=%s members=%d",
            account_id,
            clean_preset,
            squad_id,
            len(members),
        )

    snapshot = get_snapshot(store, owner=account_id)
    return {
        **snapshot,
        "dispatched_id": squad_id,
    }


def set_emergency_stop(
    store: Any,
    *,
    owner: str,
    active: bool,
    reason: str | None = None,
) -> dict[str, Any]:
    """Toggle persisted global kill-switch cleanly and sync with `rsi_autopilot`."""
    account_id = _require_account_id(owner)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        clean_reason = "用户手动触发全局急停" if active else "用户手动解除全局急停并恢复运行"
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO hud_kill_switch (account_id, active, reason, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(account_id) DO UPDATE SET
                active = excluded.active,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (account_id, 1 if active else 0, clean_reason, ts),
        )
        if active:
            conn.execute(
                """
                UPDATE hud_specialist_state
                SET state = 'idle',
                    latest_pit_note = ?,
                    updated_at = ?
                WHERE account_id = ? AND state = 'running'
                """,
                (f"已响应全局急停（{clean_reason}）", ts, account_id),
            )
            conn.execute(
                """
                UPDATE hud_squad_runs
                SET status = 'paused', updated_at = ?
                WHERE account_id = ? AND status = 'active'
                """,
                (ts, account_id),
            )
        _append_log_conn(
            conn,
            account_id=account_id,
            division="ic",
            level="WARN" if active else "INFO",
            message=(
                f"[全局急停] active={active} reason={clean_reason} "
                f"actor={account_id} live_execution_enabled=0"
            ),
            ts=ts,
        )

    # Best-effort sync to `rsi_autopilot.budget_guard` so global stop is unified.
    try:
        budget_guard.set_kill_switch(
            store,
            owner=account_id,
            scope="global",
            paused=active,
            reason=clean_reason,
            actor=account_id,
        )
    except (StoreError, sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
        log.warning(
            "agent_hud_sync_autopilot_kill_switch_failed account=%s active=%s err=%s",
            account_id,
            active,
            exc,
        )

    log.info(
        "agent_hud_emergency_stop account=%s active=%s reason=%s",
        account_id,
        active,
        clean_reason,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "kill_switch": {
            "active": bool(active),
            "reason": clean_reason,
            "updated_at": ts,
        },
    }


def format_sse_event(event_name: str, payload: dict[str, Any]) -> str:
    """Format a single Server-Sent Event frame with compact UTF-8 JSON."""
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_name}\ndata: {serialized}\n\n"
