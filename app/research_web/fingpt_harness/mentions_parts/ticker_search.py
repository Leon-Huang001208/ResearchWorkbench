"""Ticker scoring, directory/lake/watchlist lookup, and 6-digit multi-asset synthesis for `@` mentions."""

from __future__ import annotations

import re
from typing import Any

from core.observability import get_logger

from ...asset_directory import _pinyin_alias_score, pinyin_abbr
from .fallback_catalog import _FALLBACK_TICKERS

log = get_logger(__name__)

MAX_MENTION_LIMIT = 20
DEFAULT_MENTION_LIMIT = 8

_SIX_DIGIT_RE = re.compile(r"^\d{6}$")


def _clamp_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return DEFAULT_MENTION_LIMIT
    return max(1, min(MAX_MENTION_LIMIT, limit))


def _format_ticker_item(
    *,
    symbol: str,
    code: str,
    name: str,
    market: str,
    asset_type: str,
) -> dict[str, Any]:
    clean_symbol = str(symbol or "").strip()
    clean_code = str(code or clean_symbol.split(".")[0]).strip()
    clean_name = str(name or clean_symbol).strip()
    clean_market = str(market or "CN").strip().upper()
    clean_type = str(asset_type or "stock").strip().lower()
    return {
        "kind": "ticker",
        "id": clean_symbol,
        "symbol": clean_symbol,
        "code": clean_code,
        "name": clean_name,
        "market": clean_market,
        "asset_type": clean_type,
        "subtitle": f"{clean_symbol} · {clean_market}",
    }


def _score_ticker_row(row: dict[str, Any], q_low: str) -> int:
    if not q_low:
        return 10
    sym_low = str(row.get("symbol") or "").lower()
    code_low = str(row.get("code") or sym_low.split(".")[0]).lower()
    name_low = str(row.get("name") or "").lower()
    py = str(row.get("pinyin_abbr") or pinyin_abbr(str(row.get("name") or ""))).lower()
    aliases = [str(a).lower() for a in row.get("aliases") or () if str(a).strip()]

    if q_low in {sym_low, code_low, name_low} or q_low in aliases:
        return 1000
    if py and py == q_low:
        return 950
    if sym_low.startswith(q_low) or code_low.startswith(q_low):
        return 800
    if name_low.startswith(q_low):
        return 750
    if py and py.startswith(q_low):
        return 700
    if any(a.startswith(q_low) for a in aliases):
        return 650
    if q_low in name_low:
        return 500
    if q_low in sym_low or q_low in code_low:
        return 450
    if any(q_low in a for a in aliases):
        return 400
    if py and q_low in py:
        return 350
    alias_score = _pinyin_alias_score(str(row.get("name") or ""), q_low)
    if alias_score >= 270:
        return 940
    if alias_score >= 170:
        return 690
    if alias_score >= 0:
        return 340
    return 0


def _synthesize_six_digit_multi_assets(q_low: str) -> list[tuple[int, dict[str, Any]]]:
    """Synthesize direct 6-digit ETF, index, bond, CSI/CNI/Huazheng/SW index, or public fund candidates when not in catalog."""
    q_up = q_low.upper()
    csi_tr_match = re.fullmatch(r"([HNL]\d{5})(?:\.CSI)?", q_up)
    if csi_tr_match:
        code = csi_tr_match.group(1)
        return [
            (
                870,
                {
                    "symbol": f"{code}.CSI",
                    "code": code,
                    "name": f"中证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    if re.fullmatch(r"(?:000\d{3}|93\d{4}|95\d{4})\.CSI", q_up):
        code = q_up.split(".", 1)[0]
        return [
            (
                870,
                {
                    "symbol": q_up,
                    "code": code,
                    "name": f"中证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    cni_match = re.fullmatch(r"((?:98|48|97|47|92)\d{4}|CN\d{4})(?:\.CNI)?", q_up)
    if cni_match:
        code = cni_match.group(1)
        return [
            (
                870,
                {
                    "symbol": f"{code}.CNI",
                    "code": code,
                    "name": f"国证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    hz_match = re.fullmatch(r"(99\d{4}|T\d{5})(?:\.SSI)?", q_up)
    if hz_match:
        code = hz_match.group(1)
        return [
            (
                870,
                {
                    "symbol": f"{code}.SSI",
                    "code": code,
                    "name": f"华证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    if re.fullmatch(r"801\d{3}\.SI", q_up):
        code = q_up.split(".", 1)[0]
        return [
            (
                870,
                {
                    "symbol": q_up,
                    "code": code,
                    "name": f"申万行业指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    if not _SIX_DIGIT_RE.match(q_low):
        return []
    out: list[tuple[int, dict[str, Any]]] = []
    if re.match(r"^(51|56|58)\d{4}$", q_low):
        out.append(
            (
                860,
                {
                    "symbol": f"{q_low}.SH",
                    "code": q_low,
                    "name": f"上交所 ETF {q_low}",
                    "market": "CN",
                    "asset_type": "etf",
                },
            )
        )
    elif re.match(r"^159\d{3}$", q_low):
        out.append(
            (
                860,
                {
                    "symbol": f"{q_low}.SZ",
                    "code": q_low,
                    "name": f"深交所 ETF {q_low}",
                    "market": "CN",
                    "asset_type": "etf",
                },
            )
        )
    elif re.match(r"^399\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SZ",
                    "code": q_low,
                    "name": f"深证指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^899\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.BJ",
                    "code": q_low,
                    "name": f"北证指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^9[35]\d{4}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.CSI",
                    "code": q_low,
                    "name": f"中证指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^801\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SI",
                    "code": q_low,
                    "name": f"申万行业指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^(110|113|118)\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SH",
                    "code": q_low,
                    "name": f"上交所债券 {q_low}",
                    "market": "CN",
                    "asset_type": "bond",
                },
            )
        )
    elif re.match(r"^(123|127|128)\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SZ",
                    "code": q_low,
                    "name": f"深交所债券 {q_low}",
                    "market": "CN",
                    "asset_type": "bond",
                },
            )
        )
    if re.match(r"^(0[0-9]|1[016]|2[0-9]|3[0-9]|4[0-9]|5[0168])\d{4}$", q_low):
        out.append(
            (
                620,
                {
                    "symbol": f"{q_low}.OF",
                    "code": q_low,
                    "name": f"公募基金 {q_low}",
                    "market": "OF",
                    "asset_type": "fund",
                },
            )
        )
    return out


def _resolve_asset_directory(research_service: Any) -> Any:
    if research_service is None:
        return None
    asset_workspace = getattr(research_service, "asset_workspace", None)
    directory = getattr(asset_workspace, "directory", None) if asset_workspace is not None else None
    if directory is not None and callable(getattr(directory, "search", None)):
        return directory
    assets = getattr(research_service, "assets", None)
    directory = getattr(assets, "directory", None) if assets is not None else None
    if directory is not None and callable(getattr(directory, "search", None)):
        return directory
    return None


def _resolve_local_reader(research_service: Any) -> Any:
    if research_service is None:
        return None
    for candidate in (
        getattr(research_service, "local_reader", None),
        getattr(getattr(research_service, "datahub", None), "local_reader", None),
    ):
        if candidate is not None and callable(
            getattr(candidate, "search_lake_assets_cached", None)
        ):
            return candidate
    return None


def _normalize_lake_market_and_type(exchange: str, asset_type: str) -> tuple[str, str]:
    exch = str(exchange or "").strip().upper()
    atype = str(asset_type or "").strip().lower()
    if exch in {"SH", "SZ", "BJ", "CSI", "CNI", "SI", "HUAZHENG", "SSI"}:
        market = "CN"
    elif exch in {"HK", "HI"}:
        market = "HK"
    elif exch in {"US", "GI"}:
        market = "US"
    elif exch == "OF":
        market = "OF"
    else:
        market = exch or "CN"

    if atype in {"benchmark", "sw1", "global_index"}:
        norm_type = "index"
    elif atype in {"hk_stock", "us_stock"}:
        norm_type = "stock"
    elif atype == "derivatives":
        norm_type = "futures"
    else:
        norm_type = atype or "stock"
    return market, norm_type


def _resolve_multi_asset_directory(research_service: Any, orch: Any = None) -> Any:
    if research_service is not None:
        asset_workspace = getattr(research_service, "asset_workspace", None)
        multi = (
            getattr(asset_workspace, "multi_directory", None)
            if asset_workspace is not None
            else None
        )
        if multi is not None and callable(getattr(multi, "search", None)):
            return multi
    if orch is not None:
        getter = getattr(orch, "get_multi_asset_directory", None)
        if callable(getter):
            try:
                multi = getter()
                if multi is not None and callable(getattr(multi, "search", None)):
                    return multi
            except Exception as exc:  # noqa: BLE001 - degrade gracefully
                log.debug(
                    "fingpt_mentions_multi_dir_resolve_skipped",
                    error_type=type(exc).__name__,
                )
    return None


def _watchlist_ticker_rows(research_service: Any) -> list[dict[str, Any]]:
    """Read user's watchlist items so custom ETFs/funds/bonds/commodities also appear in mentions."""
    if research_service is None:
        return []
    asset_workspace = getattr(research_service, "asset_workspace", None)
    list_watchlists = getattr(asset_workspace, "list_watchlists", None)
    if not callable(list_watchlists):
        return []
    try:
        watchlists = list_watchlists() or []
    except Exception as exc:  # noqa: BLE001 - degrade gracefully
        log.debug("fingpt_mentions_watchlists_skipped", error_type=type(exc).__name__)
        return []
    rows: list[dict[str, Any]] = []
    for wl in watchlists:
        if not isinstance(wl, dict):
            continue
        for item in wl.get("items") or []:
            if not isinstance(item, dict):
                continue
            symbol = str(item.get("asset") or item.get("symbol") or "").strip()
            name = str(item.get("name") or symbol).strip()
            if not symbol:
                continue
            suffix = symbol.rsplit(".", 1)[-1].upper() if "." in symbol else ""
            market = str(item.get("market") or "").strip().upper()
            if not market:
                market = (
                    "CN"
                    if suffix in {"SH", "SZ", "BJ", "CSI", "SI", "CNI", "SSI"}
                    else (
                        "HK"
                        if suffix in {"HK", "HI"}
                        else "US" if suffix in {"US", "GI"} else suffix or "CN"
                    )
                )
            rows.append(
                {
                    "symbol": symbol,
                    "code": str(item.get("code") or symbol.split(".")[0]),
                    "name": name,
                    "market": market,
                    "asset_type": str(item.get("asset_type") or "stock"),
                    "pinyin_abbr": str(item.get("pinyin_abbr") or pinyin_abbr(name)),
                }
            )
    return rows


def search_tickers_for_mentions(
    query: str,
    *,
    research_service: Any = None,
    orch: Any = None,
    limit: int = DEFAULT_MENTION_LIMIT,
) -> list[dict[str, Any]]:
    """Search across live MarketDirectory (stocks/indices), watchlists, and multi-asset catalog."""
    bounded = _clamp_limit(limit)
    q_clean = str(query or "").strip()
    q_low = q_clean.lower()
    # Map canonical symbol -> (score, source_priority, neg_order, formatted_item)
    # source_priority: 3=live directory, 2=user watchlist, 1=curated multi-asset catalog, 0=6-digit synthesis
    candidates: dict[str, tuple[int, int, int, dict[str, Any]]] = {}

    def _upsert(score: int, priority: int, order: int, item: dict[str, Any]) -> None:
        sym_key = str(item["symbol"]).upper()
        rank = (score, priority, -order)
        existing = candidates.get(sym_key)
        if existing is None or rank > (existing[0], existing[1], existing[2]):
            candidates[sym_key] = (score, priority, -order, item)

    # 1. Query live MarketDirectory (asset_workspace.directory, fallback assets.directory)
    directory = _resolve_asset_directory(research_service)
    if directory is not None and q_clean:
        try:
            payload = directory.search(q_clean, limit=max(bounded, 16))
            raw_items = payload.get("items") if isinstance(payload, dict) else []
            for idx, row in enumerate(raw_items or []):
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("asset") or row.get("symbol") or "").strip()
                if not symbol:
                    continue
                name = str(row.get("name") or symbol)
                code = str(row.get("code") or symbol.split(".")[0])
                market = str(row.get("market") or row.get("exchange") or "CN")
                asset_type = str(row.get("asset_type") or "stock")
                row_score = _score_ticker_row(
                    {
                        "symbol": symbol,
                        "code": code,
                        "name": name,
                        "pinyin_abbr": row.get("pinyin_abbr"),
                        "aliases": row.get("aliases"),
                    },
                    q_low,
                )
                # Preserve directory's own ranking even when matched via polyphonic or provider alias
                effective_score = max(row_score, max(520, 760 - idx * 15))
                _upsert(
                    effective_score,
                    4,
                    idx,
                    _format_ticker_item(
                        symbol=symbol,
                        code=code,
                        name=name,
                        market=market,
                        asset_type=asset_type,
                    ),
                )
        except Exception as exc:  # noqa: BLE001 - mentions search must degrade gracefully
            log.debug(
                "fingpt_mentions_directory_fallback",
                error_type=type(exc).__name__,
            )

    # 1b. Query local WorkDisk unified lake dim_assets cache (<1ms, 51K+ A/HK/US/ETF/Index/Fund/Bond)
    local_reader = _resolve_local_reader(research_service)
    if local_reader is not None and q_clean:
        try:
            lake_rows = local_reader.search_lake_assets_cached(q_clean, limit=max(bounded, 16))
            for idx, row in enumerate(lake_rows or []):
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("symbol") or "").strip()
                if not symbol:
                    continue
                name = str(row.get("name") or symbol)
                code = str(row.get("code") or symbol.split(".")[0])
                market, asset_type = _normalize_lake_market_and_type(
                    str(row.get("exchange") or ""),
                    str(row.get("asset_type") or ""),
                )
                row_score = _score_ticker_row(
                    {
                        "symbol": symbol,
                        "code": code,
                        "name": name,
                        "pinyin_abbr": row.get("pinyin_abbr"),
                    },
                    q_low,
                )
                effective_score = max(row_score, max(500, 740 - idx * 15))
                _upsert(
                    effective_score,
                    3,
                    idx,
                    _format_ticker_item(
                        symbol=symbol,
                        code=code,
                        name=name,
                        market=market,
                        asset_type=asset_type,
                    ),
                )
        except Exception as exc:  # noqa: BLE001 - mentions search must degrade gracefully
            log.debug(
                "fingpt_mentions_local_lake_fallback",
                error_type=type(exc).__name__,
            )

    # 2. User watchlist entries (high priority for both empty `@` and active queries)
    for idx, row in enumerate(_watchlist_ticker_rows(research_service)):
        score = 80 if not q_clean else _score_ticker_row(row, q_low)
        if score > 0:
            _upsert(
                score + (40 if q_clean else 0),
                3,
                idx,
                _format_ticker_item(
                    symbol=row["symbol"],
                    code=row["code"],
                    name=row["name"],
                    market=row["market"],
                    asset_type=row["asset_type"],
                ),
            )

    # 3. Curated multi-asset benchmark catalog (core indices, flagship ETFs, commodities, futures, blue chips)
    # Give benchmark hits a modest relevance bonus so flagship ETFs/indices (e.g. 000300.SH, 510300.SH)
    # stay ahead of dozens of follower ETFs sharing the same pinyin prefix (e.g. `@hs300`).
    for idx, row in enumerate(_FALLBACK_TICKERS):
        score = _score_ticker_row(row, q_low)
        if score > 0:
            bonus = 100 if q_clean and score >= 650 else (20 if q_clean else 0)
            _upsert(
                score + bonus,
                2,
                idx,
                _format_ticker_item(
                    symbol=row["symbol"],
                    code=row["code"],
                    name=row["name"],
                    market=row["market"],
                    asset_type=row["asset_type"],
                ),
            )

    # 4. Full-market CN ETF + public fund + active convertible bond directory (31K+ securities)
    multi_directory = _resolve_multi_asset_directory(research_service, orch=orch)
    if multi_directory is not None and q_clean:
        try:
            multi_rows = multi_directory.search(q_clean, limit=max(bounded, 16))
            for idx, row in enumerate(multi_rows or []):
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("symbol") or "").strip()
                if not symbol:
                    continue
                score = int(row.get("_score") or _score_ticker_row(row, q_low))
                if score > 0:
                    formatted = _format_ticker_item(
                        symbol=symbol,
                        code=str(row.get("code") or symbol.split(".")[0]),
                        name=str(row.get("name") or symbol),
                        market=str(row.get("market") or "CN"),
                        asset_type=str(row.get("asset_type") or "fund"),
                    )
                    sym_key = symbol.upper()
                    existing = candidates.get(sym_key)
                    if existing is not None and existing[1] == 2:
                        # Keep flagship benchmark ranking score, but prefer official live name (with fund manager)
                        candidates[sym_key] = (
                            max(existing[0], score),
                            existing[1],
                            existing[2],
                            formatted,
                        )
                    else:
                        _upsert(score, 1, idx, formatted)
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_multi_directory_fallback", error_type=type(exc).__name__)

    # 5. Direct 6-digit ETF / index / bond / public fund synthesis when exact code is typed
    if q_clean:
        for idx, (score, row) in enumerate(_synthesize_six_digit_multi_assets(q_low)):
            sym_key = str(row["symbol"]).upper()
            if sym_key not in candidates:
                _upsert(
                    score,
                    0,
                    idx,
                    _format_ticker_item(
                        symbol=row["symbol"],
                        code=row["code"],
                        name=row["name"],
                        market=row["market"],
                        asset_type=row["asset_type"],
                    ),
                )

    ranked = sorted(
        candidates.values(),
        key=lambda entry: (entry[0], entry[1], entry[2]),
        reverse=True,
    )
    # Deduplicate alias pairs where directory returns bare `HSI` and catalog has `HSI.HI`
    final_items: list[dict[str, Any]] = []
    seen_code_type: set[tuple[str, str]] = set()
    for _, _, _, item in ranked:
        dedupe_key = (item["code"].upper(), item["asset_type"])
        if dedupe_key in seen_code_type:
            continue
        seen_code_type.add(dedupe_key)
        final_items.append(item)
        if len(final_items) >= bounded:
            break
    return final_items
