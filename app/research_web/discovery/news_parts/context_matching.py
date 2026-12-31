"""Zero-LLM deterministic context loaders and holding/watchlist/theme matching for News Center."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ...datahub import pit_facade
from .constants import (
    _CORP_SUFFIX_RE,
    _EXPLICIT_CN_BARE_RE,
    _EXPLICIT_CN_SUFFIX_RE,
    _EXPLICIT_HK_SUFFIX_RE,
    _EXPLICIT_US_CASHTAG_RE,
    _EXPLICIT_US_EXCHANGE_RE,
    _EXPLICIT_US_SUFFIX_RE,
    _GENERIC_ZH_2CHAR_BLOCKLIST,
    _INLINE_NAME_CODE_RE,
    _INLINE_PREFIX_NOISE_RE,
    _KNOWN_GLOBAL_ALIASES,
    _KNOWN_GLOBAL_DISPLAY_NAMES,
    _THEME_SPLIT_RE,
    _US_TICKER_STOPWORDS,
    _canonical_symbol,
)

log = get_logger(__name__)

_DIM_ASSET_NAMES_CACHE: dict[Path, tuple[int, dict[str, str]]] = {}


def _facade() -> Any:
    from .. import news_center

    return news_center


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def _sqlite_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _load_dim_asset_names(*, db_path: Path | None = None) -> dict[str, str]:
    """Read ``symbol -> name`` map read-only from WorkDisk PIT lake ``dim_assets`` (mtime-cached)."""
    nc = _facade()
    cache = nc._DIM_ASSET_NAMES_CACHE
    pf = nc.pit_facade
    try:
        resolved = db_path if db_path is not None else (pf.select_root() / pf.DB)
    except (pf.LakeDenied, OSError):
        return {}
    if not resolved.is_file():
        return {}
    try:
        mtime_ns = resolved.stat().st_mtime_ns
    except OSError:
        return {}
    cached = cache.get(resolved)
    if cached is not None and cached[0] == mtime_ns:
        return cached[1]
    try:
        conn = pf.open_readonly(resolved)
    except (pf.LakeDenied, sqlite3.Error, OSError):
        return {}
    try:
        if not _sqlite_table_exists(conn, "dim_assets"):
            cache[resolved] = (mtime_ns, {})
            return {}
        rows = conn.execute(
            "SELECT symbol, name FROM dim_assets WHERE name IS NOT NULL AND name != ''"
        ).fetchall()
        mapping: dict[str, str] = {}
        for row in rows:
            sym = _canonical_symbol(row["symbol"])
            name = str(row["name"] or "").strip()
            if sym and name and name.upper() != sym:
                mapping[sym] = name
        cache[resolved] = (mtime_ns, mapping)
        return mapping
    except sqlite3.Error as exc:
        log.warning("news_center_dim_assets_read_failed", error_type=type(exc).__name__)
        return {}
    finally:
        conn.close()


def _load_active_holdings(*, db_path: Path | None = None) -> list[dict[str, str]]:
    """Read active (OPEN) holdings read-only from WorkDisk PIT lake ``trade_decision_journal``."""
    pf = _facade().pit_facade
    try:
        resolved = db_path if db_path is not None else (pf.select_root() / pf.DB)
    except (pf.LakeDenied, OSError):
        return []
    if not resolved.is_file():
        return []
    try:
        conn = pf.open_readonly(resolved)
    except (pf.LakeDenied, sqlite3.Error, OSError):
        return []
    try:
        if not _sqlite_table_exists(conn, "trade_decision_journal"):
            return []
        rows = conn.execute("""
            SELECT symbol, action, snapshot_7d_json
            FROM trade_decision_journal
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 200
            """).fetchall()
        has_dim = _sqlite_table_exists(conn, "dim_assets")
        seen: dict[str, dict[str, str]] = {}
        for row in rows:
            sym = _canonical_symbol(row["symbol"])
            if not sym or sym in seen:
                continue
            action = str(row["action"] or "buy").strip().lower()
            env = _safe_json_loads(row["snapshot_7d_json"], {})
            if not isinstance(env, dict):
                env = {}
            status_val = str(
                env.get("status") or ("CLOSED" if env.get("exit_price") is not None else "OPEN")
            ).upper()
            if status_val == "CLOSED" or action in {"sell", "skip"}:
                continue
            name = str(env.get("name") or "").strip()
            if not name and has_dim:
                drow = conn.execute(
                    "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
                ).fetchone()
                if drow and drow["name"]:
                    name = str(drow["name"]).strip()
            seen[sym] = {"symbol": sym, "name": name or sym}
        return list(seen.values())
    except sqlite3.Error as exc:
        log.warning("news_center_holdings_read_failed", error_type=type(exc).__name__)
        return []
    finally:
        conn.close()


def _load_watchlist_items(research: Any) -> list[dict[str, str]]:
    """Extract current user's watchlist items from ``research.store`` (zero I/O)."""
    store = getattr(research, "store", None)
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return []
    watchlists = data.get("watchlists")
    iter_wl = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else watchlists if isinstance(watchlists, list) else []
    )
    seen: dict[str, dict[str, str]] = {}
    for wl in iter_wl:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            sym = _canonical_symbol(entry.get("asset") or entry.get("code"))
            if not sym:
                continue
            name = str(entry.get("name") or entry.get("label") or entry.get("title") or "").strip()
            existing = seen.get(sym)
            if existing is None:
                seen[sym] = {"symbol": sym, "name": name or sym}
            elif existing["name"] == sym and name:
                existing["name"] = name
    return list(seen.values())


def _load_active_logic_themes(research: Any) -> list[dict[str, Any]]:
    """Read active Logic OS themes and linked entity aliases read-only from ``logic.sqlite3``."""
    store = getattr(research, "store", None)
    root = getattr(store, "root", None)
    if not root:
        return []
    db_path = Path(root) / "logic" / "logic.sqlite3"
    if not db_path.is_file():
        return []
    try:
        conn = sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
    except (sqlite3.Error, OSError):
        return []
    try:
        if not _sqlite_table_exists(conn, "logic_themes"):
            return []
        theme_rows = conn.execute("""
            SELECT slug, name, domain, global_anchors_json, sw1_industries_json,
                   chain_json, nodes_json
            FROM logic_themes
            WHERE archived = 0
            """).fetchall()
        entities_by_slug: dict[str, list[tuple[str, str]]] = {}
        if _sqlite_table_exists(conn, "logic_entities"):
            ent_rows = conn.execute("""
                SELECT symbol, name, primary_theme_slug, secondary_themes_json
                FROM logic_entities
                WHERE archived = 0
                """).fetchall()
            for er in ent_rows:
                esym = _canonical_symbol(er["symbol"])
                ename = str(er["name"] or "").strip()
                slugs: list[str] = []
                p_slug = str(er["primary_theme_slug"] or "").strip()
                if p_slug:
                    slugs.append(p_slug)
                for sec in _safe_json_loads(er["secondary_themes_json"], []):
                    if isinstance(sec, str) and sec.strip():
                        slugs.append(sec.strip())
                for slug in slugs:
                    entities_by_slug.setdefault(slug, []).append((esym, ename))

        themes: list[dict[str, Any]] = []
        for row in theme_rows:
            slug = str(row["slug"] or "").strip()
            name = str(row["name"] or "").strip()
            if not slug or not name:
                continue
            symbols: set[str] = set()
            terms: set[str] = set()
            _add_theme_term(terms, name)
            for token in _THEME_SPLIT_RE.split(name):
                _add_theme_term(terms, token)
            for anchor in _safe_json_loads(row["global_anchors_json"], []):
                if isinstance(anchor, dict):
                    asym = _canonical_symbol(anchor.get("symbol"))
                    if asym:
                        symbols.add(asym)
                    _add_theme_term(terms, str(anchor.get("name") or ""))
            for ind in _safe_json_loads(row["sw1_industries_json"], []):
                if isinstance(ind, str) and len(ind.strip()) >= 3:
                    _add_theme_term(terms, ind)
            for coll_key in ("nodes_json", "chain_json"):
                for node in _safe_json_loads(row[coll_key], []):
                    if isinstance(node, dict):
                        for field in ("name", "title", "label"):
                            val = str(node.get(field) or "").strip()
                            if len(val) >= 3:
                                _add_theme_term(terms, val)
                    elif isinstance(node, str) and len(node.strip()) >= 3:
                        _add_theme_term(terms, node)
            for esym, ename in entities_by_slug.get(slug, []):
                if esym:
                    symbols.add(esym)
                _add_theme_term(terms, ename)
            themes.append(
                {
                    "slug": slug,
                    "name": name,
                    "symbols": sorted(symbols),
                    "terms": sorted(terms),
                }
            )
        return themes
    except sqlite3.Error as exc:
        log.warning("news_center_logic_themes_read_failed", error_type=type(exc).__name__)
        return []
    finally:
        conn.close()


def _is_blocked_short_name(name: str) -> bool:
    clean = name.strip()
    if len(clean) < 2:
        return True
    if len(clean) == 2 and clean in _GENERIC_ZH_2CHAR_BLOCKLIST:
        return True
    return bool(clean.isascii() and clean.upper() in _US_TICKER_STOPWORDS)


def _add_theme_term(bucket: set[str], raw: str) -> None:
    term = raw.strip()
    if not term or _is_blocked_short_name(term):
        return
    if term.isascii() and len(term) < 3:
        return
    bucket.add(term)


def _company_name_aliases(name: str) -> list[str]:
    """Return exact company full name and safe unambiguous stripped short name(s)."""
    clean = str(name or "").strip()
    if not clean:
        return []
    out: list[str] = []
    if not _is_blocked_short_name(clean):
        out.append(clean)
    # Strip trailing corporate suffixes iteratively (e.g. "腾讯控股" -> "腾讯", "小米集团-W" -> "小米")
    stripped = clean
    for _ in range(3):
        nxt = _CORP_SUFFIX_RE.sub("", stripped).strip()
        if not nxt or nxt == stripped:
            break
        stripped = nxt
    if (
        stripped
        and stripped != clean
        and not _is_blocked_short_name(stripped)
        and (not stripped.isascii() or len(stripped) >= 4)
    ):
        out.append(stripped)
    return out


@dataclass(frozen=True)
class _CompiledAssetRule:
    symbol: str
    name: str
    bare_cn_code: str
    bare_hk5_code: str
    bare_us_ticker: str
    zh_names: tuple[str, ...]
    ascii_patterns: tuple[re.Pattern[str], ...]


def _compile_asset_rule(entry: dict[str, Any]) -> _CompiledAssetRule | None:
    sym = _canonical_symbol(entry.get("symbol"))
    if not sym:
        return None
    name = str(entry.get("name") or sym).strip() or sym
    bare = sym.split(".", 1)[0]
    bare_cn = bare if re.fullmatch(r"\d{6}", bare) and sym.endswith((".SH", ".SZ", ".BJ")) else ""
    bare_hk5 = bare if re.fullmatch(r"\d{5}", bare) and sym.endswith(".HK") else ""
    bare_us = ""
    if (
        (sym.endswith(".US") or "." not in sym)
        and re.fullmatch(r"[A-Z]{2,5}", bare)
        and bare not in _US_TICKER_STOPWORDS
    ):
        bare_us = bare

    zh_names: list[str] = []
    ascii_pats: list[re.Pattern[str]] = []
    aliases = _company_name_aliases(name) if name != sym else []
    for known_sym, known_aliases in _KNOWN_GLOBAL_ALIASES:
        if sym == known_sym:
            for ka in known_aliases:
                if ka not in aliases:
                    aliases.append(ka)
    for alias in aliases:
        if alias.isascii():
            ascii_pats.append(
                re.compile(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", re.IGNORECASE)
            )
        else:
            zh_names.append(alias)
    if bare_us:
        ascii_pats.append(re.compile(rf"(?<![A-Za-z0-9]){re.escape(bare_us)}(?![A-Za-z0-9])"))
    return _CompiledAssetRule(
        symbol=sym,
        name=name,
        bare_cn_code=bare_cn,
        bare_hk5_code=bare_hk5,
        bare_us_ticker=bare_us,
        zh_names=tuple(dict.fromkeys(zh_names)),
        ascii_patterns=tuple(ascii_pats),
    )


def _clean_inline_company_name(raw: str) -> str:
    """Strip leading narrative/verb/punctuation prefixes from an inline name before ``(code)``."""
    name = str(raw or "").strip("·* \t\n\r")
    if raw.startswith(("*ST", "ST", "*st", "st")):
        name = raw.strip()
    for _ in range(3):
        m = _INLINE_PREFIX_NOISE_RE.match(name)
        if not m:
            break
        rest = name[m.end() :].strip()
        if len(rest) < 2:
            break
        name = rest
    if len(name) < 2 or len(name) > 12 or name.isdigit():
        return ""
    if _is_blocked_short_name(name):
        return ""
    if name.isascii() and len(name) < 3:
        return ""
    return name


def _extract_inline_asset_names(text: str) -> dict[str, str]:
    """Extract deterministic ``symbol -> company name`` pairs from patterns like ``伟明环保(603568.SH)``."""
    names: dict[str, str] = {}
    for m in _INLINE_NAME_CODE_RE.finditer(text):
        raw_name = m.group(1)
        raw_code = m.group(2).strip().upper()
        if re.fullmatch(r"[A-Z]{2,5}", raw_code):
            if raw_code in _US_TICKER_STOPWORDS:
                continue
            sym = f"{raw_code}.US"
        else:
            sym = _canonical_symbol(raw_code)
        if not sym or sym in names:
            continue
        clean_name = _clean_inline_company_name(raw_name)
        if clean_name and clean_name.upper() != sym and clean_name.upper() != sym.split(".", 1)[0]:
            names[sym] = clean_name
    return names


def _extract_explicit_symbols(text: str) -> list[str]:
    """Deterministically extract explicit A/HK/US securities mentioned in text."""
    found: list[str] = []
    seen: set[str] = set()

    def _add(sym: str) -> None:
        canon = _canonical_symbol(sym)
        if canon and canon not in seen:
            seen.add(canon)
            found.append(canon)

    for m in _EXPLICIT_CN_SUFFIX_RE.finditer(text):
        _add(f"{m.group(1)}.{m.group(2).upper()}")
    for m in _EXPLICIT_CN_BARE_RE.finditer(text):
        _add(m.group(1))
    for m in _EXPLICIT_HK_SUFFIX_RE.finditer(text):
        _add(f"{m.group(1).zfill(5)}.HK")
    for m in _EXPLICIT_US_SUFFIX_RE.finditer(text):
        ticker = m.group(1)
        if ticker not in _US_TICKER_STOPWORDS:
            _add(f"{ticker}.US")
    for m in _EXPLICIT_US_EXCHANGE_RE.finditer(text):
        ticker = m.group(1)
        if ticker not in _US_TICKER_STOPWORDS:
            _add(f"{ticker}.US")
    for m in _EXPLICIT_US_CASHTAG_RE.finditer(text):
        ticker = m.group(1)
        if ticker not in _US_TICKER_STOPWORDS:
            _add(f"{ticker}.US")
    for sym, aliases in _KNOWN_GLOBAL_ALIASES:
        for alias in aliases:
            if alias.isascii():
                if re.search(
                    rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text, re.IGNORECASE
                ):
                    _add(sym)
                    break
            elif alias in text:
                _add(sym)
                break
    return found


def _rule_matches_text(rule: _CompiledAssetRule, text: str, explicit_set: set[str]) -> bool:
    if rule.symbol in explicit_set:
        return True
    if rule.bare_cn_code and re.search(rf"(?<!\d){rule.bare_cn_code}(?!\d)", text):
        return True
    if rule.bare_hk5_code and re.search(rf"(?<!\d){rule.bare_hk5_code}(?!\d)", text):
        return True
    for zh in rule.zh_names:
        if zh in text:
            return True
    for pat in rule.ascii_patterns:
        if pat.search(text):
            return True
    return False


@dataclass(frozen=True)
class _CompiledThemeRule:
    slug: str
    name: str
    symbols: frozenset[str]
    zh_terms: tuple[str, ...]
    ascii_patterns: tuple[re.Pattern[str], ...]


def _compile_theme_rule(theme: dict[str, Any]) -> _CompiledThemeRule | None:
    slug = str(theme.get("slug") or "").strip()
    name = str(theme.get("name") or "").strip()
    if not slug or not name:
        return None
    raw_terms = list(theme.get("terms") or [])
    if not raw_terms:
        tmp: set[str] = set()
        _add_theme_term(tmp, name)
        for token in _THEME_SPLIT_RE.split(name):
            _add_theme_term(tmp, token)
        raw_terms = sorted(tmp)
    zh_terms: list[str] = []
    ascii_pats: list[re.Pattern[str]] = []
    for term in raw_terms:
        clean = str(term or "").strip()
        if not clean or _is_blocked_short_name(clean):
            continue
        if clean.isascii():
            if len(clean) >= 3:
                ascii_pats.append(
                    re.compile(rf"(?<![A-Za-z0-9]){re.escape(clean)}(?![A-Za-z0-9])", re.IGNORECASE)
                )
        else:
            zh_terms.append(clean)
    symbols = frozenset(_canonical_symbol(s) for s in (theme.get("symbols") or []) if s)
    return _CompiledThemeRule(
        slug=slug,
        name=name,
        symbols=symbols,
        zh_terms=tuple(dict.fromkeys(zh_terms)),
        ascii_patterns=tuple(ascii_pats),
    )


def _match_logic_themes(
    compiled_themes: list[_CompiledThemeRule],
    text: str,
    matched_assets: set[str],
) -> list[dict[str, str]]:
    if not compiled_themes:
        return []
    hits: list[dict[str, str]] = []
    for theme in compiled_themes:
        matched = bool(theme.symbols and (theme.symbols & matched_assets))
        if not matched:
            for zh in theme.zh_terms:
                if zh in text:
                    matched = True
                    break
        if not matched:
            for pat in theme.ascii_patterns:
                if pat.search(text):
                    matched = True
                    break
        if matched:
            hits.append({"slug": theme.slug, "name": theme.name})
    hits.sort(key=lambda item: item["slug"])
    return hits[:4]


def _annotate_events_context(
    events: list[dict[str, Any]],
    *,
    holdings: list[dict[str, Any]] | None = None,
    watchlist: list[dict[str, Any]] | None = None,
    logic_themes: list[dict[str, Any]] | None = None,
    asset_names: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically attach holding, watchlist, asset, name, and Logic OS theme matches."""
    holding_rules = [
        rule for entry in (holdings or []) if (rule := _compile_asset_rule(entry)) is not None
    ]
    holding_symbols = {rule.symbol for rule in holding_rules}
    watchlist_rules = [
        rule
        for entry in (watchlist or [])
        if (rule := _compile_asset_rule(entry)) is not None and rule.symbol not in holding_symbols
    ]
    theme_rules = [
        rule for entry in (logic_themes or []) if (rule := _compile_theme_rule(entry)) is not None
    ]

    holding_hits: dict[str, int] = {rule.symbol: 0 for rule in holding_rules}
    holding_names: dict[str, str] = {rule.symbol: rule.name for rule in holding_rules}
    watchlist_hits: dict[str, int] = {rule.symbol: 0 for rule in watchlist_rules}
    watchlist_names: dict[str, str] = {rule.symbol: rule.name for rule in watchlist_rules}
    dim_names = asset_names or {}

    for ev in events:
        combined = " ".join(
            part
            for part in (
                str(ev.get("title") or ""),
                str(ev.get("titleEn") or ""),
                str(ev.get("text") or ""),
            )
            if part
        )
        explicit_syms = _extract_explicit_symbols(combined)
        explicit_set = set(explicit_syms)
        inline_names = _extract_inline_asset_names(combined) if explicit_syms else {}

        ev_holdings: list[dict[str, str]] = []
        for rule in holding_rules:
            if _rule_matches_text(rule, combined, explicit_set):
                ev_holdings.append({"symbol": rule.symbol, "name": rule.name})
                holding_hits[rule.symbol] += 1

        ev_watchlist: list[dict[str, str]] = []
        for rule in watchlist_rules:
            if _rule_matches_text(rule, combined, explicit_set):
                ev_watchlist.append({"symbol": rule.symbol, "name": rule.name})
                watchlist_hits[rule.symbol] += 1

        assets_ordered: list[str] = []
        assets_seen: set[str] = set()
        for sym in (
            [item["symbol"] for item in ev_holdings]
            + [item["symbol"] for item in ev_watchlist]
            + explicit_syms
        ):
            if sym not in assets_seen:
                assets_seen.add(sym)
                assets_ordered.append(sym)

        ev_asset_names: dict[str, str] = {}
        for sym in assets_ordered:
            resolved_name = ""
            h_name = holding_names.get(sym, "")
            if h_name and h_name.upper() != sym:
                resolved_name = h_name
            if not resolved_name:
                w_name = watchlist_names.get(sym, "")
                if w_name and w_name.upper() != sym:
                    resolved_name = w_name
            if not resolved_name:
                resolved_name = inline_names.get(sym, "")
            if not resolved_name:
                d_name = dim_names.get(sym, "")
                if d_name and d_name.upper() != sym:
                    resolved_name = d_name
            if not resolved_name:
                resolved_name = _KNOWN_GLOBAL_DISPLAY_NAMES.get(sym, "")
            if resolved_name:
                ev_asset_names[sym] = resolved_name

        ev_themes = _match_logic_themes(theme_rules, combined, assets_seen)

        ev["matched_holdings"] = ev_holdings
        ev["matched_watchlist"] = ev_watchlist
        ev["matched_assets"] = assets_ordered
        ev["matched_asset_names"] = ev_asset_names
        ev["matched_logic_themes"] = ev_themes

    holdings_stats = [
        {"symbol": sym, "name": holding_names[sym], "hits": hits}
        for sym, hits in sorted(holding_hits.items(), key=lambda pair: (-pair[1], pair[0]))
        if hits > 0
    ]
    watchlist_stats = [
        {"symbol": sym, "name": watchlist_names[sym], "hits": hits}
        for sym, hits in sorted(watchlist_hits.items(), key=lambda pair: (-pair[1], pair[0]))
        if hits > 0
    ]
    return holdings_stats, watchlist_stats


__all__ = [
    "_DIM_ASSET_NAMES_CACHE",
    "_CompiledAssetRule",
    "_CompiledThemeRule",
    "_add_theme_term",
    "_annotate_events_context",
    "_clean_inline_company_name",
    "_company_name_aliases",
    "_compile_asset_rule",
    "_compile_theme_rule",
    "_extract_explicit_symbols",
    "_extract_inline_asset_names",
    "_is_blocked_short_name",
    "_load_active_holdings",
    "_load_active_logic_themes",
    "_load_dim_asset_names",
    "_load_watchlist_items",
    "_match_logic_themes",
    "_rule_matches_text",
    "_safe_json_loads",
    "_sqlite_table_exists",
    "pit_facade",
]
