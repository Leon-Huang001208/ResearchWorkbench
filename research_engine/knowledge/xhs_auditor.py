"""XHS blogger PIT claim auditor, published_raw date repairer & red/black ranking generator.

Implements V2-3.8:
1. Deterministically repairs `published_raw` relative/short dates (`昨天`, `前天`, `N天前`, `N小时前`,
   `MM-DD`, `YYYY年MM月DD日`) anchored to `observed_at` (Asia/Shanghai with UTC+8 fallback when
   tzdata is absent), rejecting future dates (`cand > observed_date`) and handling Feb 29 leap years,
   while strictly isolating posts with missing/unparseable dates (`missing_isolated`).
2. Flags every `crawl_gap` month (< 5 valid-date posts) across the observed span.
3. Verifies forward-looking claims strictly PIT with explicit `entry_lag_days=1` (next trading day
   after `pub_date` to eliminate post-close same-day lookahead), keeping T+5 and T+20 sample counts
   strictly separated (never substituting T+5 into T+20 win rate).
4. Atomically writes ranking & tactic debunk cards to `<wiki_root>/06-methodology/xhs-audit/`
   with strict `source_tier: social`, `crawl_gap` disclosures, and valid V2 dual-zone frontmatter.
"""

from __future__ import annotations

import bisect
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.research_web.llm_wiki.graph_schema import (
    AtomicIntelCard,
    compute_atom_id,
    dump_frontmatter,
    utc_now_iso,
    utc_today_str,
)
from app.research_web.llm_wiki.graph_vault import (
    apply_one_hop_update,
    submit_intake_atom,
    verify_workdisk_volume_uuid,
)
from app.research_web.llm_wiki.wiki_index import rebuild_wiki_index
from app.research_web.research_skills.unified_store_adapter import (
    DEFAULT_UNIFIED_LAKE_DB,
    UnifiedStoreAdapter,
)
from core.observability import get_logger
from core.symbols import normalize_a_share_symbol

log = get_logger(__name__)

DEFAULT_XHS_DB_PATH = Path("/Volumes/WorkDisk/Data/财经博主资料库/资料索引.sqlite")


def _shanghai_tz() -> tzinfo:
    try:
        return ZoneInfo("Asia/Shanghai")
    except (ZoneInfoNotFoundError, KeyError):
        return timezone(timedelta(hours=8))


_SHANGHAI_TZ: tzinfo = _shanghai_tz()

_DATE_ORIGIN_PRIORITY: dict[str, int] = {
    "exact_value": 4,
    "parsed_absolute_raw": 3,
    "parsed_md_raw": 2,
    "parsed_relative_raw": 1,
    "missing_isolated": 0,
}

_ISO_DATE_RE = re.compile(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})")
_MD_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[-/.月](\d{1,2})(?:日)?(?!\d)")
_DAYS_AGO_RE = re.compile(r"(\d{1,3})\s*天前")
_HOURS_AGO_RE = re.compile(r"(\d{1,2})\s*小时前")
_MINS_AGO_RE = re.compile(r"(\d{1,2})\s*分钟前")
_A_SHARE_CODE_RE = re.compile(r"(?<!\d)(60\d{4}|688\d{3}|00\d{4}|30\d{4}|92\d{4})(?!\d)")

_BULLISH_KWS = (
    "看多",
    "看涨",
    "做多",
    "有望上涨",
    "创新高",
    "走强",
    "收大蛋",
    "收中大蛋",
    "加仓",
    "抄底",
    "主升浪",
    "突破",
    "反弹",
    "牛市",
    "机会",
    "性价比不错",
    "性价比较高",
    "继续涨",
    "拉升",
    "起飞",
    "上攻",
    "低吸",
)
_BEARISH_KWS = (
    "看空",
    "看跌",
    "做空",
    "偏弱",
    "回调",
    "下跌",
    "见顶",
    "减仓",
    "清仓",
    "谨慎",
    "风险",
    "暴跌",
    "跳水",
    "碎蛋",
    "调整",
    "走弱",
    "逃顶",
    "回避",
    "承压",
)

# Benchmark & ETF proxies verified present in Option-A dim_assets/bars_daily_raw
_MARKET_PROXY_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("超长债", "利率债", "国债", "债市", "债基", "信用债", "长债"), "511260.SH", "十年国债ETF"),
    (("黄金", "金价", "贵金属", "伦敦金", "COMEX"), "518880.SH", "黄金ETF"),
    (("纳指", "纳斯达克", "美股", "美国股票", "标普"), "513100.SH", "纳指ETF"),
    (("恒生科技", "港股", "恒指"), "513180.SH", "恒生科技ETF"),
    (("创业板",), "399006.SZ", "创业板指"),
    (("科创", "科创50"), "588000.SH", "科创50ETF"),
    (("半导体", "芯片", "算力", "存储"), "512480.SH", "半导体ETF"),
    (("通信", "光模块"), "515880.SH", "通信ETF"),
    (("白酒", "茅台", "消费"), "512690.SH", "酒ETF"),
    (("红利", "高股息"), "510880.SH", "红利ETF"),
    (("医药", "创新药"), "512010.SH", "医药ETF"),
    (("煤炭",), "515220.SH", "煤炭ETF"),
    (("银行",), "512800.SH", "银行ETF"),
    (("券商", "证券"), "512880.SH", "证券ETF"),
    (("中证1000", "小盘", "微盘"), "000852.SH", "中证1000"),
    (("中证500",), "000905.SH", "中证500"),
    (("沪深300",), "000300.SH", "沪深300"),
    (("A股", "大盘", "上证", "指数"), "000001.SH", "上证指数"),
)

_TACTIC_SCHOOLS: tuple[dict[str, Any], ...] = (
    {
        "school_id": "short_term_hot_money",
        "name": "短线打板 / 连板接力 / 寻龙战法",
        "keywords": ("打板", "连板", "龙头", "寻龙", "涨停", "竞价", "情绪周期", "接力", "游资"),
        "pit_risk_note": "高度依赖次日开盘竞价与涨跌停流动性，社媒只晒成功交割单、极易存在严重幸存者偏差。",
    },
    {
        "school_id": "bond_intraday_timing",
        "name": "超长债基 / 利率债日内收蛋择时",
        "keywords": ("超长债", "债基", "收蛋", "碎蛋", "利率债", "信用债", "久期"),
        "pit_risk_note": "日内债市波动与公募基金净值存在 T+0/申赎费与样本口径错配，短期预测混合/未定占比高。",
    },
    {
        "school_id": "quant_backtest_factor",
        "name": "量化多因子 / 回测策略流派",
        "keywords": ("量化", "因子", "回测", "夏普", "卡玛", "动量", "轮动", "实盘"),
        "pit_risk_note": "未披露交易成本、未做涨跌停/ST 过滤与样本外 OOS 单次释放的帖子一律视作未过 quant_audit R1-R10。",
    },
    {
        "school_id": "macro_market_timing",
        "name": "宏观大势 / 择时逃顶抄底流派",
        "keywords": ("大盘", "见顶", "抄底", "牛市", "熊市", "美联储", "降息", "流动性", "汇率"),
        "pit_risk_note": "模糊时间窗口与“两头堵”话术高发，必须限定清晰交易日窗口（T+5/T+20）与明确方向才可核验。",
    },
    {
        "school_id": "fundamental_industry_grassroots",
        "name": "个股基本面 / 产业链草根调研流派",
        "keywords": ("财报", "估值", "基本面", "产业链", "订单", "产能", "渠道", "调研", "护城河"),
        "pit_risk_note": "相对具备边际信息价值，但仍须遵守 social 信源分级——只取机制与线索，财务定数必须回查正式公告。",
    },
)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(text)
        tmp_name = tmp.name
    os.replace(tmp_name, path)


@dataclass(frozen=True)
class ParsedPublishDate:
    iso_date: str | None
    origin: str  # "exact_value" | "parsed_absolute_raw" | "parsed_md_raw" | "parsed_relative_raw" | "missing_isolated"


@dataclass(frozen=True)
class BloggerAuditRecord:
    author_id: int
    display_name: str
    category: str
    excluded: bool
    history_end_reached: bool
    total_posts: int
    valid_date_posts: int
    isolated_no_date_posts: int
    total_claims: int
    forward_claims: int
    pit_tested_5d: int
    pit_wins_5d: int
    pit_win_rate_5d_pct: float | None
    pit_tested_20d: int
    pit_wins_20d: int
    pit_win_rate_20d_pct: float | None
    manual_confirmed: int
    manual_contradicted: int
    manual_mixed: int
    manual_inconclusive: int
    manual_decisive_win_pct: float | None
    combined_verdict: str
    tactic_tags: list[str] = field(default_factory=list)


def _parse_observed_dt(observed_at: str | None) -> datetime | None:
    if not observed_at:
        return None
    text = str(observed_at).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        m = _ISO_DATE_RE.search(text)
        if not m:
            return None
        dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=_SHANGHAI_TZ)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_SHANGHAI_TZ)
    return dt.astimezone(_SHANGHAI_TZ)


def parse_xhs_published_date(
    published_raw: str | None,
    published_value: str | None,
    observed_at: str | None,
) -> ParsedPublishDate:
    """Deterministically repair XHS `published_raw` dates anchored to `observed_at`.

    Strictly rejects future dates beyond `observed_at.date()` and handles Feb 29 leap years.
    Posts with empty or unparseable date strings are strictly isolated (`missing_isolated`).
    """
    if published_value and re.match(r"^\d{4}-\d{2}-\d{2}", str(published_value).strip()):
        return ParsedPublishDate(str(published_value).strip()[:10], "exact_value")

    raw = str(published_raw or "").strip()
    if not raw:
        return ParsedPublishDate(None, "missing_isolated")

    # 1. Explicit full date YYYY-MM-DD / YYYY.MM.DD / YYYY年MM月DD日
    m_full = _ISO_DATE_RE.search(raw)
    if m_full:
        try:
            d = date(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)))
            return ParsedPublishDate(d.isoformat(), "parsed_absolute_raw")
        except ValueError:
            return ParsedPublishDate(None, "missing_isolated")

    obs_dt = _parse_observed_dt(observed_at)
    if obs_dt is None:
        return ParsedPublishDate(None, "missing_isolated")

    # 2. Relative markers anchored to observed_at
    if "今天" in raw or "刚刚" in raw:
        return ParsedPublishDate(obs_dt.date().isoformat(), "parsed_relative_raw")
    if "昨天" in raw:
        return ParsedPublishDate(
            (obs_dt.date() - timedelta(days=1)).isoformat(), "parsed_relative_raw"
        )
    if "前天" in raw:
        return ParsedPublishDate(
            (obs_dt.date() - timedelta(days=2)).isoformat(), "parsed_relative_raw"
        )
    m_days = _DAYS_AGO_RE.search(raw)
    if m_days:
        days = int(m_days.group(1))
        return ParsedPublishDate(
            (obs_dt.date() - timedelta(days=days)).isoformat(), "parsed_relative_raw"
        )
    m_hours = _HOURS_AGO_RE.search(raw)
    if m_hours:
        hours = int(m_hours.group(1))
        return ParsedPublishDate(
            (obs_dt - timedelta(hours=hours)).date().isoformat(), "parsed_relative_raw"
        )
    m_mins = _MINS_AGO_RE.search(raw)
    if m_mins:
        mins = int(m_mins.group(1))
        return ParsedPublishDate(
            (obs_dt - timedelta(minutes=mins)).date().isoformat(), "parsed_relative_raw"
        )

    # 3. Short MM-DD date: strictly enforce <= obs_dt.date() and handle Feb 29 leap year fallback
    m_md = _MD_DATE_RE.search(raw)
    if m_md:
        month, day = int(m_md.group(1)), int(m_md.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            for year_offset in range(5):
                cand_year = obs_dt.year - year_offset
                try:
                    cand = date(cand_year, month, day)
                except ValueError:
                    continue
                if cand <= obs_dt.date():
                    return ParsedPublishDate(cand.isoformat(), "parsed_md_raw")

    return ParsedPublishDate(None, "missing_isolated")


def detect_crawl_gap_months(
    valid_dates: list[str],
    *,
    min_posts_per_month: int = 5,
) -> tuple[list[str], dict[str, int]]:
    """Identify every YYYY-MM across [min_month..max_month] with fewer than `min_posts_per_month` posts."""
    ym_counts = Counter(d[:7] for d in valid_dates if len(d) >= 7)
    if not ym_counts:
        return [], {}
    min_ym = min(ym_counts.keys())
    max_ym = max(ym_counts.keys())
    y, m = int(min_ym[:4]), int(min_ym[5:7])
    end_y, end_m = int(max_ym[:4]), int(max_ym[5:7])
    gaps: list[str] = []
    while (y, m) <= (end_y, end_m):
        ym = f"{y:04d}-{m:02d}"
        if ym_counts.get(ym, 0) < min_posts_per_month:
            gaps.append(ym)
        m += 1
        if m > 12:
            m = 1
            y += 1
    return gaps, dict(sorted(ym_counts.items()))


def infer_claim_direction(text: str) -> str:
    """Classify claim directional stance as bullish, bearish, or neutral_or_ambiguous."""
    bull_hits = sum(1 for kw in _BULLISH_KWS if kw in text)
    bear_hits = sum(1 for kw in _BEARISH_KWS if kw in text)
    if bull_hits > 0 and bear_hits == 0:
        return "bullish"
    if bear_hits > 0 and bull_hits == 0:
        return "bearish"
    if bull_hits >= bear_hits + 2:
        return "bullish"
    if bear_hits >= bull_hits + 2:
        return "bearish"
    return "neutral_or_ambiguous"


def resolve_claim_proxy_symbol(
    claim_text: str, market_label: str, subject: str
) -> tuple[str | None, str]:
    """Map a claim to an Option-A lake symbol (6-digit stock code or verified benchmark/ETF proxy)."""
    combined = f"{subject} {market_label} {claim_text}"
    m_code = _A_SHARE_CODE_RE.search(combined)
    if m_code:
        sym = normalize_a_share_symbol(m_code.group(1))
        return sym, f"个股:{sym}"
    for keywords, proxy_sym, proxy_name in _MARKET_PROXY_RULES:
        if any(kw in combined for kw in keywords):
            return proxy_sym, proxy_name
    return None, ""


class _PitPriceCache:
    """Lightweight read-only PIT forward-return lookup backed by Option-A UnifiedStoreAdapter."""

    def __init__(self, adapter: UnifiedStoreAdapter | None, *, entry_lag_days: int = 1) -> None:
        self._adapter = adapter
        self._entry_lag_days = max(0, int(entry_lag_days))
        self._series: dict[str, tuple[list[str], list[float]]] = {}

    def _load(self, symbol: str) -> tuple[list[str], list[float]]:
        if symbol in self._series:
            return self._series[symbol]
        if self._adapter is None or not self._adapter.lake_available:
            self._series[symbol] = ([], [])
            return ([], [])
        bars = self._adapter.read_adjusted_bars(symbol, adjust="qfq")
        dates = [
            str(b["trade_date"])
            for b in bars
            if b.get("close") is not None and float(b["close"]) > 0
        ]
        closes = [
            float(b["close"]) for b in bars if b.get("close") is not None and float(b["close"]) > 0
        ]
        self._series[symbol] = (dates, closes)
        return dates, closes

    def forward_returns(self, symbol: str, pub_date: str) -> tuple[float | None, float | None]:
        """Compute strict PIT T+5 and T+20 forward returns entering after `pub_date`.

        With default `entry_lag_days=1`, entry occurs on the first trading day strictly AFTER
        `pub_date` (`bisect_right`), preventing lookahead from post-close/evening social posts.
        """
        dates, closes = self._load(symbol)
        if not dates:
            return None, None
        idx = (
            bisect.bisect_right(dates, pub_date)
            if self._entry_lag_days >= 1
            else bisect.bisect_left(dates, pub_date)
        )
        if idx >= len(dates):
            return None, None
        p0 = closes[idx]
        if p0 <= 0:
            return None, None
        ret_5 = (closes[idx + 5] / p0 - 1.0) if idx + 5 < len(closes) else None
        ret_20 = (closes[idx + 20] / p0 - 1.0) if idx + 20 < len(closes) else None
        return ret_5, ret_20


def audit_xhs_bloggers(
    *,
    xhs_db_path: Path | str = DEFAULT_XHS_DB_PATH,
    lake_db_path: Path | str | None = DEFAULT_UNIFIED_LAKE_DB,
    wiki_root: Path | str | None = None,
    write_wiki_outputs: bool = True,
    require_workdisk_uuid: bool = True,
    entry_lag_days: int = 1,
) -> dict[str, Any]:
    """Run complete blogger PIT claim audit & write red/black ranking into 06-methodology/xhs-audit/."""
    xhs_path = Path(xhs_db_path)
    if not xhs_path.is_file():
        raise FileNotFoundError(f"xhs_sqlite_missing:{xhs_path}")

    adapter = (
        UnifiedStoreAdapter(db_path=lake_db_path)
        if lake_db_path is not None and Path(lake_db_path).is_file()
        else None
    )
    price_cache = _PitPriceCache(adapter, entry_lag_days=entry_lag_days)

    con = sqlite3.connect(f"file:{xhs_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        authors_rows = [
            dict(r) for r in con.execute("SELECT * FROM authors ORDER BY id").fetchall()
        ]
        excluded_ids = {
            int(r[0])
            for r in con.execute("SELECT author_id FROM author_scope_exclusions").fetchall()
        }
        finished_ids = {
            int(r[0])
            for r in con.execute(
                "SELECT DISTINCT author_id FROM author_inventory_runs WHERE history_end_reached = 1"
            ).fetchall()
        }
        posts_rows = [dict(r) for r in con.execute("SELECT id, author_id FROM posts").fetchall()]
        post_to_author = {int(r["id"]): int(r["author_id"]) for r in posts_rows}

        obs_rows = [
            dict(r)
            for r in con.execute(
                "SELECT id, post_id, observed_at, published_raw, published_value, published_precision, title "
                "FROM post_observations"
            ).fetchall()
        ]
        mc_rows = [
            dict(r)
            for r in con.execute(
                "SELECT id, observation_id, market, market_date, stance_time FROM market_contexts"
            ).fetchall()
        ]
        claim_rows = [
            dict(r)
            for r in con.execute(
                "SELECT id, market_context_id, original_claim, subject FROM claims"
            ).fetchall()
        ]
        outcome_rows = [
            dict(r) for r in con.execute("SELECT claim_id, status FROM claim_outcomes").fetchall()
        ]
    finally:
        con.close()

    # 1. Repair dates per post observation using strict precision priority (exact > absolute > md > relative)
    obs_date_map: dict[int, ParsedPublishDate] = {}
    post_best_date: dict[int, ParsedPublishDate] = {}
    date_origin_counts: Counter[str] = Counter()

    for obs in obs_rows:
        parsed = parse_xhs_published_date(
            obs.get("published_raw"), obs.get("published_value"), obs.get("observed_at")
        )
        obs_id = int(obs["id"])
        post_id = int(obs["post_id"])
        obs_date_map[obs_id] = parsed
        date_origin_counts[parsed.origin] += 1
        prev = post_best_date.get(post_id)
        if (
            prev is None
            or _DATE_ORIGIN_PRIORITY[parsed.origin] > _DATE_ORIGIN_PRIORITY[prev.origin]
        ):
            post_best_date[post_id] = parsed

    author_posts: dict[int, list[int]] = defaultdict(list)
    for post_id, author_id in post_to_author.items():
        author_posts[author_id].append(post_id)

    valid_post_dates = [
        post_best_date[pid].iso_date
        for pid in post_to_author
        if pid in post_best_date and post_best_date[pid].iso_date is not None
    ]
    isolated_no_date_posts_total = sum(
        1
        for pid in post_to_author
        if pid not in post_best_date or post_best_date[pid].iso_date is None
    )
    crawl_gap_months, _monthly_post_counts = detect_crawl_gap_months(
        valid_post_dates, min_posts_per_month=5
    )

    # 2. Index market_contexts & manual claim_outcomes
    mc_by_id = {int(r["id"]): r for r in mc_rows}
    obs_to_post = {int(r["id"]): int(r["post_id"]) for r in obs_rows}
    outcomes_by_claim: dict[int, list[str]] = defaultdict(list)
    for out in outcome_rows:
        outcomes_by_claim[int(out["claim_id"])].append(str(out["status"]))

    author_stats: dict[int, dict[str, Any]] = defaultdict(
        lambda: {
            "total_claims": 0,
            "forward_claims": 0,
            "pit_tested_5d": 0,
            "pit_wins_5d": 0,
            "pit_tested_20d": 0,
            "pit_wins_20d": 0,
            "manual_confirmed": 0,
            "manual_contradicted": 0,
            "manual_mixed": 0,
            "manual_inconclusive": 0,
            "tactics": Counter(),
        }
    )
    tactic_stats: dict[str, dict[str, Any]] = {
        s["school_id"]: {
            "school_id": s["school_id"],
            "name": s["name"],
            "pit_risk_note": s["pit_risk_note"],
            "claims_count": 0,
            "forward_claims": 0,
            "pit_tested_5d": 0,
            "pit_wins_5d": 0,
            "pit_tested_20d": 0,
            "pit_wins_20d": 0,
            "manual_confirmed": 0,
            "manual_contradicted": 0,
        }
        for s in _TACTIC_SCHOOLS
    }

    total_pit_tested_5d = 0
    total_pit_wins_5d = 0
    total_pit_tested_20d = 0
    total_pit_wins_20d = 0
    total_isolated_claims = 0

    for claim in claim_rows:
        cid = int(claim["id"])
        mc = mc_by_id.get(int(claim["market_context_id"]))
        if mc is None:
            continue
        obs_id = int(mc["observation_id"])
        post_id = obs_to_post.get(obs_id)
        if post_id is None:
            continue
        author_id = post_to_author.get(post_id)
        if author_id is None:
            continue

        st = author_stats[author_id]
        st["total_claims"] += 1
        claim_text = str(claim.get("original_claim") or "")
        subject = str(claim.get("subject") or "")
        market_label = str(mc.get("market") or "")
        stance_time = str(mc.get("stance_time") or "")
        combined_text = f"{market_label} {subject} {claim_text}"

        matched_schools = [
            s["school_id"]
            for s in _TACTIC_SCHOOLS
            if any(kw in combined_text for kw in s["keywords"])
        ]
        for sid in matched_schools:
            st["tactics"][sid] += 1
            tactic_stats[sid]["claims_count"] += 1

        c_outcomes = outcomes_by_claim.get(cid, [])
        for status in c_outcomes:
            if status == "confirmed":
                st["manual_confirmed"] += 1
                for sid in matched_schools:
                    tactic_stats[sid]["manual_confirmed"] += 1
            elif status == "contradicted":
                st["manual_contradicted"] += 1
                for sid in matched_schools:
                    tactic_stats[sid]["manual_contradicted"] += 1
            elif status == "mixed":
                st["manual_mixed"] += 1
            elif status == "inconclusive":
                st["manual_inconclusive"] += 1

        if stance_time != "forward_looking":
            continue
        st["forward_claims"] += 1
        for sid in matched_schools:
            tactic_stats[sid]["forward_claims"] += 1

        parsed_date = post_best_date.get(post_id) or obs_date_map.get(obs_id)
        if parsed_date is None or parsed_date.iso_date is None:
            total_isolated_claims += 1
            continue

        direction = infer_claim_direction(claim_text)
        if direction == "neutral_or_ambiguous":
            continue
        proxy_sym, _ = resolve_claim_proxy_symbol(claim_text, market_label, subject)
        if not proxy_sym:
            continue

        ret_5, ret_20 = price_cache.forward_returns(proxy_sym, parsed_date.iso_date)
        if ret_5 is not None:
            win_5 = (ret_5 > 0) if direction == "bullish" else (ret_5 < 0)
            st["pit_tested_5d"] += 1
            total_pit_tested_5d += 1
            if win_5:
                st["pit_wins_5d"] += 1
                total_pit_wins_5d += 1
            for sid in matched_schools:
                tactic_stats[sid]["pit_tested_5d"] += 1
                if win_5:
                    tactic_stats[sid]["pit_wins_5d"] += 1

        # Strictly separate T+20 count — never substitute T+5 into T+20 metrics
        if ret_20 is not None:
            win_20 = (ret_20 > 0) if direction == "bullish" else (ret_20 < 0)
            st["pit_tested_20d"] += 1
            total_pit_tested_20d += 1
            if win_20:
                st["pit_wins_20d"] += 1
                total_pit_wins_20d += 1
            for sid in matched_schools:
                tactic_stats[sid]["pit_tested_20d"] += 1
                if win_20:
                    tactic_stats[sid]["pit_wins_20d"] += 1

    # 3. Build per-blogger audit table
    blogger_records: list[BloggerAuditRecord] = []
    verdict_counts: Counter[str] = Counter()

    for author in authors_rows:
        aid = int(author["id"])
        is_excl = aid in excluded_ids
        pids = author_posts.get(aid, [])
        valid_p = sum(
            1 for pid in pids if pid in post_best_date and post_best_date[pid].iso_date is not None
        )
        iso_p = len(pids) - valid_p
        st = author_stats[aid]
        pit_n5 = int(st["pit_tested_5d"])
        pit_w5 = int(st["pit_wins_5d"])
        pit_wr5 = round(pit_w5 / pit_n5 * 100.0, 1) if pit_n5 > 0 else None

        pit_n20 = int(st["pit_tested_20d"])
        pit_w20 = int(st["pit_wins_20d"])
        pit_wr20 = round(pit_w20 / pit_n20 * 100.0, 1) if pit_n20 > 0 else None

        m_conf = int(st["manual_confirmed"])
        m_cont = int(st["manual_contradicted"])
        m_decisive = m_conf + m_cont
        m_wr = round(m_conf / m_decisive * 100.0, 1) if m_decisive > 0 else None

        if is_excl:
            verdict = "EXCLUDED"
        elif pit_n20 >= 3 and pit_wr20 is not None:
            if pit_wr20 >= 60.0 and (m_wr is None or m_wr >= 50.0):
                verdict = "RED_WORTH_TRACKING"
            elif pit_wr20 < 45.0:
                verdict = "BLACK_LOW_WIN_OR_CONTRARIAN"
            else:
                verdict = "MIXED_CAUTION"
        elif m_decisive >= 3 and m_wr is not None:
            if m_wr >= 60.0:
                verdict = "RED_WORTH_TRACKING"
            elif m_wr < 45.0:
                verdict = "BLACK_LOW_WIN_OR_CONTRARIAN"
            else:
                verdict = "MIXED_CAUTION"
        else:
            verdict = "UNVERIFIED_INSUFFICIENT_SAMPLE"

        verdict_counts[verdict] += 1
        top_tactics = [k for k, _ in st["tactics"].most_common(2)]
        blogger_records.append(
            BloggerAuditRecord(
                author_id=aid,
                display_name=str(author.get("display_name") or f"author_{aid}"),
                category=str(author.get("category") or "未分类"),
                excluded=is_excl,
                history_end_reached=aid in finished_ids,
                total_posts=len(pids),
                valid_date_posts=valid_p,
                isolated_no_date_posts=iso_p,
                total_claims=int(st["total_claims"]),
                forward_claims=int(st["forward_claims"]),
                pit_tested_5d=pit_n5,
                pit_wins_5d=pit_w5,
                pit_win_rate_5d_pct=pit_wr5,
                pit_tested_20d=pit_n20,
                pit_wins_20d=pit_w20,
                pit_win_rate_20d_pct=pit_wr20,
                manual_confirmed=m_conf,
                manual_contradicted=m_cont,
                manual_mixed=int(st["manual_mixed"]),
                manual_inconclusive=int(st["manual_inconclusive"]),
                manual_decisive_win_pct=m_wr,
                combined_verdict=verdict,
                tactic_tags=top_tactics,
            )
        )

    order_rank = {
        "RED_WORTH_TRACKING": 0,
        "MIXED_CAUTION": 1,
        "BLACK_LOW_WIN_OR_CONTRARIAN": 2,
        "UNVERIFIED_INSUFFICIENT_SAMPLE": 3,
        "EXCLUDED": 4,
    }
    blogger_records.sort(
        key=lambda r: (
            order_rank[r.combined_verdict],
            -(r.pit_tested_20d + r.manual_confirmed + r.manual_contradicted),
            -(r.pit_win_rate_20d_pct if r.pit_win_rate_20d_pct is not None else -1.0),
            -r.total_claims,
        )
    )

    tactic_cards: list[dict[str, Any]] = []
    for t in tactic_stats.values():
        n5 = int(t["pit_tested_5d"])
        n20 = int(t["pit_tested_20d"])
        wr5 = round(int(t["pit_wins_5d"]) / n5 * 100.0, 1) if n5 > 0 else None
        wr20 = round(int(t["pit_wins_20d"]) / n20 * 100.0, 1) if n20 > 0 else None
        tactic_cards.append({**t, "pit_win_rate_5d_pct": wr5, "pit_win_rate_20d_pct": wr20})

    author_count = len(authors_rows)
    summary = {
        "generated_at": utc_now_iso(),
        "source_tier": "social",
        "allows_exact_numbers": False,
        "entry_basis": (
            f"strict_next_trading_day_T+{entry_lag_days}"
            if entry_lag_days >= 1
            else "same_or_next_trading_day_T+0"
        ),
        "xhs_db_path": str(xhs_path),
        "lake_pit_enabled": adapter is not None and adapter.lake_available,
        "total_authors": author_count,
        "excluded_authors": len(excluded_ids),
        "history_finished_authors": len(finished_ids),
        "total_posts": len(posts_rows),
        "valid_date_posts": len(valid_post_dates),
        "isolated_no_date_posts": isolated_no_date_posts_total,
        "date_origin_counts_observations": dict(date_origin_counts),
        "pit_date_span": (
            f"{min(valid_post_dates)}..{max(valid_post_dates)}" if valid_post_dates else ""
        ),
        "crawl_gap_months_count": len(crawl_gap_months),
        "crawl_gap_months": crawl_gap_months,
        "total_claims": len(claim_rows),
        "isolated_no_date_forward_claims": total_isolated_claims,
        "pit_tested_5d_claims": total_pit_tested_5d,
        "overall_pit_win_rate_5d_pct": (
            round(total_pit_wins_5d / total_pit_tested_5d * 100.0, 1)
            if total_pit_tested_5d > 0
            else None
        ),
        "pit_tested_20d_claims": total_pit_tested_20d,
        "overall_pit_win_rate_20d_pct": (
            round(total_pit_wins_20d / total_pit_tested_20d * 100.0, 1)
            if total_pit_tested_20d > 0
            else None
        ),
        "verdict_distribution": dict(verdict_counts),
        "tactic_cards": tactic_cards,
        "bloggers": [asdict(b) for b in blogger_records],
    }

    written_files: list[str] = []
    if write_wiki_outputs and wiki_root is not None:
        wiki_path = Path(wiki_root)
        if require_workdisk_uuid:
            verify_workdisk_volume_uuid(wiki_path)
        audit_dir = wiki_path / "06-methodology" / "xhs-audit"
        audit_dir.mkdir(parents=True, exist_ok=True)
        now_iso = utc_now_iso()
        today = utc_today_str()

        json_path = audit_dir / "xhs_audit_summary.json"
        _atomic_write_text(json_path, json.dumps(summary, ensure_ascii=False, indent=2))
        written_files.append(str(json_path))

        ranking_meta = {
            "id": "meth_xhs_red_black_ranking",
            "title": f"小红书 {author_count} 财经博主 PIT 打假红黑榜",
            "domain": "06-methodology",
            "node_type": "methodology",
            "sw1": "",
            "sw2": "",
            "themes": ["社媒打假", "情绪反指"],
            "entities": [],
            "aliases": ["xhs-red-black-ranking"],
            "source_tier": "social",
            "active_era": "Era-1",
            "status": "active",
            "created_at": now_iso,
            "updated_at": now_iso,
            "last_reviewed_at": today,
            "applied_atoms": [],
        }
        red_list = [b for b in blogger_records if b.combined_verdict == "RED_WORTH_TRACKING"]
        black_list = [
            b for b in blogger_records if b.combined_verdict == "BLACK_LOW_WIN_OR_CONTRARIAN"
        ]
        mixed_list = [b for b in blogger_records if b.combined_verdict == "MIXED_CAUTION"]

        md_lines = [
            dump_frontmatter(ranking_meta),
            f"# 小红书 {author_count} 财经博主 PIT 打假红黑榜",
            "",
            "> **信源分级声明 (`source_tier: social`, `allows_exact_numbers: false`)**：本档案源自非正式社交媒体观察库，仅用于战法打假、情绪反指与草根线索体检，**严禁将博主观点直接引用作财务定数或投资依据**。",
            f"> **时间断档与入场口径警示 (`crawl_gap` / `{summary['entry_basis']}`)**：全跨度 `{summary['pit_date_span'] or '--'}` 内共有 **{len(crawl_gap_months)} 个低密度月（<5 帖）**：`{', '.join(crawl_gap_months) if crawl_gap_months else '无'}`；另已严格隔离 **{isolated_no_date_posts_total} 篇无日期帖**；所有日级帖子严格按发帖日次一交易日入场且 T+5 与 T+20 独立核算。",
            "",
            "## Current Active Thesis",
            "",
            f"- **当前范式 (`active_era`)**: `Era-1`（起始：{today}）",
            f"- **核心活逻辑**: {author_count} 位博主共 {len(posts_rows)} 帖 / {len(claim_rows)} claims；去重帖子有效日期 {len(valid_post_dates)} 篇、隔离无日期帖 {isolated_no_date_posts_total} 篇；独立 T+5 PIT 核验 {total_pit_tested_5d} 条（胜率 `{summary['overall_pit_win_rate_5d_pct'] if summary['overall_pit_win_rate_5d_pct'] is not None else '--'}%`）、独立 T+20 PIT 核验 {total_pit_tested_20d} 条（胜率 `{summary['overall_pit_win_rate_20d_pct'] if summary['overall_pit_win_rate_20d_pct'] is not None else '--'}%`）。",
            f"- **分级统计**: 红榜（可跟踪线索）`{len(red_list)}` 人 · 警示（混合/分化）`{len(mixed_list)}` 人 · 黑榜（低胜率/潜在反指）`{len(black_list)}` 人 · 样本不足待核 `{verdict_counts.get('UNVERIFIED_INSUFFICIENT_SAMPLE', 0)}` 人 · 已移出范围 `{len(excluded_ids)}` 人。",
            "- **失效底线**: 任何博主若抓取未完成（`history_end_reached=False`）或集中在 `crawl_gap` 窗口，其胜率仅作阶段参考，不得跨牛熊外推。",
            "",
            "### 关联节点",
            "- [[meth_xhs_audit|社媒与卖方信源分级打假档案]]",
            "- [[meth_xhs_tactics_cards|小红书常见流派战法 PIT 打假卡]]",
            "- [[meth_pit_rules|严格 PIT 时间因果与防雪崩知识铁律]]",
            "",
            f"### 全量 {author_count} 位博主逐一审计清单",
            "",
            "| # | 博主 | 分类 | 历史抓完 | 有效帖/无日期隔离 | Claims(前瞻) | T+5 PIT(胜率) | T+20 PIT(胜率) | 人工核验(证实/证伪) | 分级结论 |",
            "| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
        for idx, b in enumerate(blogger_records, start=1):
            wr5_s = (
                f"{b.pit_tested_5d} ({b.pit_win_rate_5d_pct}%)"
                if b.pit_win_rate_5d_pct is not None
                else f"{b.pit_tested_5d} (--)"
            )
            wr20_s = (
                f"{b.pit_tested_20d} ({b.pit_win_rate_20d_pct}%)"
                if b.pit_win_rate_20d_pct is not None
                else f"{b.pit_tested_20d} (--)"
            )
            fin_s = "是" if b.history_end_reached else "未完"
            safe_name = b.display_name.replace("|", "/")
            safe_cat = b.category.replace("|", "/")
            md_lines.append(
                f"| {idx} | {safe_name} | {safe_cat} | {fin_s} | {b.valid_date_posts}/{b.isolated_no_date_posts} | {b.total_claims}({b.forward_claims}) | {wr5_s} | {wr20_s} | {b.manual_confirmed}/{b.manual_contradicted} | `{b.combined_verdict}` |"
            )

        md_lines.extend(
            [
                "",
                "## Thesis Evolution Ledger",
                "",
                f"### Era-1（{today} ~ Present | status: ACTIVE）",
                f"- **核心驱动**: 基于 Option-A 统一仓与 `published_raw` 修复建立 {author_count} 博主首版 PIT 基准红黑榜",
                "- **演变记录**:",
                f"  - `{today}` [Init] 完成 {author_count} 博主、{len(posts_rows)} 帖、{len(claim_rows)} claims 审计，隔离 {isolated_no_date_posts_total} 篇无日期帖并标定 {len(crawl_gap_months)} 个 `crawl_gap` 月。",
                "",
            ]
        )
        ranking_md = audit_dir / "xhs_red_black_ranking.md"
        _atomic_write_text(ranking_md, "\n".join(md_lines))
        written_files.append(str(ranking_md))

        tactics_meta = {
            "id": "meth_xhs_tactics_cards",
            "title": "小红书常见流派战法 PIT 打假卡",
            "domain": "06-methodology",
            "node_type": "methodology",
            "sw1": "",
            "sw2": "",
            "themes": ["社媒打假", "战法验真"],
            "entities": [],
            "aliases": ["xhs-tactics-audit-cards"],
            "source_tier": "social",
            "active_era": "Era-1",
            "status": "active",
            "created_at": now_iso,
            "updated_at": now_iso,
            "last_reviewed_at": today,
            "applied_atoms": [],
        }
        t_lines = [
            dump_frontmatter(tactics_meta),
            "# 小红书常见流派战法 PIT 打假卡",
            "",
            "> **信源分级声明 (`source_tier: social`)**：所有战法必须经 Option-A 统一仓严格 T+1 入场 PIT 验真与 `quant_audit` R1–R10 门禁检验，绝不轻信社媒口述胜率。",
            "",
            "## Current Active Thesis",
            "",
            f"- **当前范式 (`active_era`)**: `Era-1`（起始：{today}）",
            "- **核心活逻辑**: 拆解小红书 5 大高频财经流派战法的独立 T+5 / T+20 PIT 核验样本、幸存者偏差陷阱与可用边界。",
            "",
            "### 关联节点",
            "- [[meth_xhs_audit|社媒与卖方信源分级打假档案]]",
            f"- [[meth_xhs_red_black_ranking|小红书 {author_count} 财经博主 PIT 打假红黑榜]]",
            "",
            "### 五大流派战法打假明细",
            "",
            "| 流派战法 | 关联 Claims | 前瞻 Claims | T+5 PIT / 胜率 | T+20 PIT / 胜率 | 人工证实 / 证伪 | 关键打假与风控提示 |",
            "| :--- | ---: | ---: | :---: | :---: | :---: | :--- |",
        ]
        for card in tactic_cards:
            w5 = (
                f"{card['pit_tested_5d']} / {card['pit_win_rate_5d_pct']}%"
                if card["pit_win_rate_5d_pct"] is not None
                else f"{card['pit_tested_5d']} / --"
            )
            w20 = (
                f"{card['pit_tested_20d']} / {card['pit_win_rate_20d_pct']}%"
                if card["pit_win_rate_20d_pct"] is not None
                else f"{card['pit_tested_20d']} / --"
            )
            t_lines.append(
                f"| {card['name']} | {card['claims_count']} | {card['forward_claims']} | {w5} | {w20} | {card['manual_confirmed']} / {card['manual_contradicted']} | {card['pit_risk_note']} |"
            )
        t_lines.extend(
            [
                "",
                "## Thesis Evolution Ledger",
                "",
                f"### Era-1（{today} ~ Present | status: ACTIVE）",
                "- **核心驱动**: 社媒高频战法与 Option-A 统一仓严格 T+1 入场 PIT 价格核验对照",
                "- **演变记录**:",
                f"  - `{today}` [Init] 生成 5 大流派战法打假卡，绑定 `crawl_gap` 与 `source_tier: social` 警示。",
                "",
            ]
        )
        tactics_md = audit_dir / "xhs_tactics_audit_cards.md"
        _atomic_write_text(tactics_md, "\n".join(t_lines))
        written_files.append(str(tactics_md))

        parent_node = wiki_path / "06-methodology" / "meth_xhs_audit.md"
        if parent_node.is_file():
            atom_claim = (
                f"完成小红书 {author_count} 博主 / {len(posts_rows)} 帖 / {len(claim_rows)} claims 逐博主打假红黑榜（严格 T+{entry_lag_days} 入场）："
                f"去重有效日期帖 {len(valid_post_dates)}、隔离无日期帖 {isolated_no_date_posts_total}、"
                f"标定 {len(crawl_gap_months)} 个 crawl_gap 月，T+5 核验 {total_pit_tested_5d} 条、T+20 核验 {total_pit_tested_20d} 条"
            )
            atom = AtomicIntelCard(
                source_id="xhs_auditor_v2_strict_pit",
                source_tier="social",
                claim=atom_claim,
                event_date=today,
                title=f"小红书 {author_count} 博主严格 PIT 红黑榜更新",
                evidence="产物：[[meth_xhs_red_black_ranking]] 与 [[meth_xhs_tactics_cards]]",
                suggested_route="Reinforce",
                atom_id=compute_atom_id(
                    source_id="xhs_auditor_v2_strict_pit",
                    claim=atom_claim,
                    event_date=today,
                    target_hint="meth_xhs_audit",
                ),
            )
            submit_intake_atom(wiki_path, atom)
            apply_one_hop_update(
                wiki_path,
                atom,
                ["meth_xhs_audit"],
                route="Reinforce",
                hop_depth=0,
                max_targets=1,
                rebuild_index=False,
            )
        rebuild_wiki_index(wiki_path)

    summary["written_files"] = written_files
    log.info(
        "xhs_blogger_audit_completed",
        authors=author_count,
        posts=len(posts_rows),
        claims=len(claim_rows),
        pit_tested_5d=total_pit_tested_5d,
        pit_tested_20d=total_pit_tested_20d,
        crawl_gaps=len(crawl_gap_months),
    )
    return summary
