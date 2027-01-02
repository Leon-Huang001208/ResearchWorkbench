"""Tests for Step 3 Backend: Deterministic K-Line Annotator & Strict PIT Engine."""

from __future__ import annotations

import copy
import csv
import math
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_kline_annotator import (
    ALL_LAYERS,
    DEFAULT_DATA_PATHS,
    DataSourcePaths,
    InvalidKlineRequestError,
    SymbolNotFoundError,
    analyze_symbol_kline,
    clear_data_cache,
    normalize_symbol,
    parse_layers,
    parse_prompt_instructions,
    router,
)
from app.research_web.store import StoreError

pl = pytest.importorskip("polars")

API_PREFIX = "/api/research/f5-kline"


def _build_app(
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
    data_paths: DataSourcePaths | None = None,
    user_disabled: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(router)
    if data_paths is not None:
        app.state.kline_data_paths = data_paths

    if principal_id is not None:
        app.state.report_principal_resolver = lambda _request: {"principal_id": principal_id}
    else:
        app.state.report_principal_resolver = None

    if user_disabled:

        @app.middleware("http")
        async def _inject_disabled_user(request, call_next):
            class _User:
                enabled = False

            request.state.user = _User()
            return await call_next(request)

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
            headers={"Cache-Control": "private, no-store"},
        )

    return TestClient(app)


def _trading_dates(start: date, count: int) -> list[str]:
    out: list[str] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _write_synthetic_lake(
    tmp_path: Path,
    *,
    symbol: str = "603919.SH",
    n_bars: int = 420,
    mutate_after: str | None = None,
) -> DataSourcePaths:
    """Create deterministic synthetic parquet + CSV lake exclusively for unit tests."""
    dates = _trading_dates(date(2024, 6, 3), n_bars)
    rows: list[dict[str, Any]] = []

    # Build wave-like price trajectory with clear swings, BOS, FVG, and high-volume OB
    for i, td in enumerate(dates):
        phase = i / 18.0
        base = 20.0 + 0.015 * i + 2.4 * math.sin(phase) + 0.7 * math.cos(i / 6.0)
        o = base - 0.12 * math.sin(i * 0.7)
        c = base + 0.15 * math.cos(i * 0.5)
        h = max(o, c) + 0.32
        lo = min(o, c) - 0.32
        vol = 1_000_000.0 * (1.0 + 0.25 * abs(math.sin(i * 0.3)))

        # Inject a clean bullish FVG & high-volume bullish Order Block around bar 310
        if i == 309:
            o, c = base + 0.4, base - 0.25  # opposing bearish candle (OB+)
            h, lo = o + 0.15, c - 0.15
            vol = 950_000.0
        elif i == 310:
            o, c = base + 0.2, base + 1.45  # big bullish impulse
            h, lo = c + 0.2, o - 0.05
            vol = 2_800_000.0
        elif i == 311:
            o, c = base + 1.55, base + 1.85  # creates bullish FVG: low[311] > high[309]
            h, lo = c + 0.15, base + 1.30
            vol = 1_400_000.0

        # Wildly mutate bars strictly AFTER `mutate_after` to prove zero look-ahead
        if mutate_after is not None and td > mutate_after:
            o *= 7.5
            h = o * 1.4
            lo = o * 0.6
            c = o * 1.25
            vol *= 50.0

        rows.append(
            {
                "symbol": symbol,
                "trade_date": td,
                "asset_type": "stock",
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(lo, 4),
                "close": round(c, 4),
                "volume": round(vol, 2),
                "pct_chg": 0.0,
                "pe_ttm": 18.5,
                "pb_mrq": 2.4,
            }
        )

    bars_path = tmp_path / "bars_daily_raw.parquet"
    pl.DataFrame(rows).write_parquet(bars_path)

    # Index bars with a distinct symbol
    idx_rows = [
        {
            "symbol": "000300.SH",
            "name": "沪深300",
            "kind": "benchmark",
            "trade_date": r["trade_date"],
            "open": r["open"] * 180.0,
            "high": r["high"] * 180.0,
            "low": r["low"] * 180.0,
            "close": r["close"] * 180.0,
            "volume": r["volume"] * 10.0,
            "pct_chg": 0.0,
        }
        for r in rows
    ]
    idx_path = tmp_path / "index_daily_bars.parquet"
    pl.DataFrame(idx_rows).write_parquet(idx_path)

    # Macro PIT series (with future mutation after `mutate_after`)
    macro_rows: list[dict[str, Any]] = []
    for i, td in enumerate(dates):
        bond_val = 1.75 - 0.0005 * i
        vix_val = 18.0 + 3.0 * math.sin(i / 25.0)
        m1m2_val = 0.8 + 0.5 * math.cos(i / 40.0)
        pmi_val = 50.8 + 0.7 * math.sin(i / 30.0)
        if mutate_after is not None and td > mutate_after:
            bond_val = 9.99
            vix_val = 85.0
            m1m2_val = -25.0
            pmi_val = 30.0
        for sid, val in (
            ("CN_BOND_10Y", bond_val),
            ("US_VIX_INDEX", vix_val),
            ("CN_M1_M2_SCISSORS", m1m2_val),
            ("CN_CAIXIN_PMI_MFG", pmi_val),
        ):
            macro_rows.append(
                {
                    "series_id": sid,
                    "business_date": td,
                    "available_at": td,
                    "value": round(val, 4),
                }
            )
    macro_path = tmp_path / "macro_series_pit.parquet"
    pl.DataFrame(macro_rows).write_parquet(macro_path)

    # ETF shares PIT (510300.SH proxy with T+1 available_at)
    etf_rows: list[dict[str, Any]] = []
    for i, td in enumerate(dates[:-1]):
        avail = dates[i + 1]
        flow = 1.5e8 * math.sin(i / 15.0)
        if mutate_after is not None and avail > mutate_after:
            flow = -9.9e10
        etf_rows.append(
            {
                "symbol": "510300.SH",
                "trade_date": td,
                "available_at": avail,
                "shares": 6.5e10 + i * 1e7,
                "est_net_flow_cny": flow,
                "aum_cny": 2.6e11,
            }
        )
    etf_path = tmp_path / "etf_shares_pit.parquet"
    pl.DataFrame(etf_rows).write_parquet(etf_path)

    # dim_assets metadata
    dim_path = tmp_path / "dim_assets.parquet"
    pl.DataFrame(
        [
            {
                "symbol": symbol,
                "name": "金徽酒",
                "asset_type": "stock",
                "sector_sw1": "食品饮料",
                "sector_sw2": "白酒",
            }
        ]
    ).write_parquet(dim_path)

    # CSI dividend CSV
    div_csv = tmp_path / "csi_dividend_daily.csv"
    with div_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "date",
                "csi_div_close",
                "open",
                "high",
                "low",
                "volume",
                "csi_div_tri",
                "csi_all",
                "pb_lf",
                "dividend_yield_pct",
            ],
        )
        writer.writeheader()
        for i, td in enumerate(dates):
            px = 5000.0 + 1.2 * i + 120.0 * math.sin(i / 20.0)
            writer.writerow(
                {
                    "date": td,
                    "csi_div_close": f"{px:.3f}",
                    "open": f"{px - 8:.3f}",
                    "high": f"{px + 18:.3f}",
                    "low": f"{px - 20:.3f}",
                    "volume": "50000000",
                    "csi_div_tri": f"{px * 1.4:.3f}",
                    "csi_all": f"{px * 0.9:.3f}",
                    "pb_lf": "0.78",
                    "dividend_yield_pct": "5.35",
                }
            )

    return DataSourcePaths(
        bars_daily_raw=bars_path,
        index_daily_bars=idx_path,
        macro_series_pit=macro_path,
        etf_shares_pit=etf_path,
        dim_assets=dim_path,
        csi_dividend_csv=div_csv,
    )


def _strip_timing(payload: dict[str, Any]) -> dict[str, Any]:
    copied = copy.deepcopy(payload)
    copied.pop("compute_ms", None)
    return copied


# ── 1. Unit Tests: Symbol Normalization & Prompt/Layer Parsing ───────────────


def test_symbol_normalization_and_validation() -> None:
    assert normalize_symbol("603919.SH") == "603919.SH"
    assert normalize_symbol("603919") == "603919.SH"
    assert normalize_symbol("sh603919") == "603919.SH"
    assert normalize_symbol("sh.600519") == "600519.SH"
    assert normalize_symbol("600519.SS") == "600519.SH"
    assert normalize_symbol("510300") == "510300.SH"
    assert normalize_symbol("515080.sh") == "515080.SH"
    assert normalize_symbol("000300") == "000300.SH"
    assert normalize_symbol("000300.SH") == "000300.SH"
    assert normalize_symbol("H00922.CSI") == "H00922.CSI"
    assert normalize_symbol("000922") == "H00922.CSI"
    assert normalize_symbol("sz000001") == "000001.SZ"
    assert normalize_symbol("159915") == "159915.SZ"

    for bad in ("", "   ", "../etc/passwd", "603919/SH", "603919..SH", "A" * 40):
        with pytest.raises(InvalidKlineRequestError):
            normalize_symbol(bad)


def test_layer_and_prompt_zero_token_parsing() -> None:
    assert parse_layers("all") == list(ALL_LAYERS)
    assert parse_layers("sr,fvg,ma200") == ["support_resistance", "fvg_zones", "ma200"]
    assert parse_layers(["bos", "ob"]) == ["bos_points", "order_blocks"]
    with pytest.raises(InvalidKlineRequestError):
        parse_layers("unknown_layer")

    layers, lb = parse_prompt_instructions("只看支撑阻力与缺口")
    assert layers == ["support_resistance", "fvg_zones"]
    assert lb is None

    layers2, lb2 = parse_prompt_instructions("帮我看近120日200日线和BOS突破")
    assert "ma200" in layers2 and "bos_points" in layers2
    assert lb2 == 120


# ── 2. Strict PIT Mutation Test (ZERO Look-Ahead Proof) ──────────────────────


def test_strict_pit_mutation_changes_zero_annotations_at_as_of(tmp_path: Path) -> None:
    """Mutating EVERY bar, macro point, and ETF flow AFTER ``as_of`` MUST change ZERO fields."""
    clear_data_cache()
    as_of_cutoff = "2025-10-15"  # Mid-week Wednesday to also prove causal weekly RSI!

    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"
    dir_a.mkdir()
    dir_b.mkdir()

    paths_baseline = _write_synthetic_lake(dir_a, symbol="603919.SH", n_bars=420, mutate_after=None)
    paths_mutated = _write_synthetic_lake(
        dir_b, symbol="603919.SH", n_bars=420, mutate_after=as_of_cutoff
    )

    res_baseline = analyze_symbol_kline(
        "603919.SH", lookback=250, as_of=as_of_cutoff, data_paths=paths_baseline
    )
    clear_data_cache()
    res_mutated = analyze_symbol_kline(
        "603919.SH", lookback=250, as_of=as_of_cutoff, data_paths=paths_mutated
    )

    assert res_baseline["as_of"] <= as_of_cutoff
    assert res_mutated["as_of"] == res_baseline["as_of"]
    assert _strip_timing(res_baseline) == _strip_timing(res_mutated)

    # Confirm every emitted date across all structures is strictly <= as_of
    for sr in res_baseline["support_resistance"]:
        assert sr["last_touch_date"] <= as_of_cutoff
    for bos in res_baseline["bos_points"]:
        assert bos["date"] <= as_of_cutoff
        assert bos["ref_swing_date"] <= as_of_cutoff
    for fvg in res_baseline["fvg_zones"]:
        assert fvg["start_date"] <= as_of_cutoff
        assert fvg["end_date"] <= as_of_cutoff
        if fvg["filled_date"] is not None:
            assert fvg["filled_date"] <= as_of_cutoff
    for ob in res_baseline["order_blocks"]:
        assert ob["date"] <= as_of_cutoff
        assert ob["end_date"] <= as_of_cutoff
    for tz in res_baseline["timing_zones"]:
        assert tz["start_date"] <= as_of_cutoff
        assert tz["end_date"] <= as_of_cutoff


# ── 3. Deterministic Geometry, Accuracy Stats & CSV Fallback ─────────────────


def test_deterministic_geometry_structures_and_honest_accuracy(tmp_path: Path) -> None:
    clear_data_cache()
    paths = _write_synthetic_lake(tmp_path, symbol="603919.SH", n_bars=420)
    res = analyze_symbol_kline("603919", lookback=250, data_paths=paths)

    assert res["symbol"] == "603919.SH"
    assert res["name"] == "金徽酒"
    assert res["engine_mode"] == "deterministic_zero_token"
    assert res["token_cost"] == 0
    assert res["bars_count"] == 250

    # Support & Resistance bands: at most 3 resistance + 3 support with valid coordinates
    resists = [x for x in res["support_resistance"] if x["kind"] == "resistance"]
    supports = [x for x in res["support_resistance"] if x["kind"] == "support"]
    assert 1 <= len(resists) <= 3
    assert 1 <= len(supports) <= 3
    for item in res["support_resistance"]:
        assert item["band_low"] <= item["price"] <= item["band_high"]
        assert item["touches"] >= 1
        assert 0.0 <= item["strength_score"] <= 100.0

    # BOS, FVG, Order Blocks detected from injected synthetic structure
    assert len(res["bos_points"]) >= 1
    assert len(res["fvg_zones"]) >= 1
    assert len(res["order_blocks"]) >= 1

    # Indicators & causal weekly RSI
    latest = res["indicators"]["latest"]
    assert latest["rsi14"] is not None and 0.0 <= latest["rsi14"] <= 100.0
    assert latest["weekly_rsi14"] is not None and 0.0 <= latest["weekly_rsi14"] <= 100.0
    assert latest["ma200"] is not None

    # Contiguous timing zones covering full display window
    zones = res["timing_zones"]
    assert len(zones) >= 1
    assert zones[0]["start_date"] == res["window_start"]
    assert zones[-1]["end_date"] == res["window_end"]
    for z in zones:
        assert z["regime"] in {"bullish", "cautious", "risk"}
        assert len(z["factor_breakdown"]) == 4
        assert {v["division"] for v in z["division_verdicts"]} == {
            "total",
            "industry",
            "quant",
            "redteam",
        }

    # Accuracy stats strictly honest
    acc = res["accuracy_stats"]
    assert acc["lookback_bars"] == 420
    assert "0 前视" in acc["honesty_note"]
    for key in ("support_bounce", "resistance_reject", "bos_bullish", "bos_bearish"):
        stat = acc[key]
        if stat["trials"] == 0:
            assert stat["win_rate_pct"] is None
        else:
            assert 0.0 <= stat["win_rate_pct"] <= 100.0

    # CSI dividend CSV fallback works when symbol not in parquets
    div_res = analyze_symbol_kline("H00922.CSI", lookback=180, data_paths=paths)
    assert div_res["symbol"] == "H00922.CSI"
    assert "csi_dividend_daily.csv" in div_res["data_source"]
    assert div_res["bars_count"] == 180


def test_short_history_accuracy_stats_never_fabricates_zero_trial_rates(tmp_path: Path) -> None:
    clear_data_cache()
    paths = _write_synthetic_lake(tmp_path, symbol="603919.SH", n_bars=18)
    res = analyze_symbol_kline("603919.SH", lookback=30, data_paths=paths)

    acc = res["accuracy_stats"]
    assert acc["lookback_bars"] == 18
    assert acc["support_bounce"] == {"trials": 0, "win_rate_pct": None, "avg_fwd_10d_pct": None}
    assert acc["resistance_reject"] == {"trials": 0, "win_rate_pct": None, "avg_fwd_10d_pct": None}
    assert acc["bos_bullish"] == {"trials": 0, "win_rate_pct": None, "avg_fwd_20d_pct": None}
    assert acc["bos_bearish"] == {"trials": 0, "win_rate_pct": None, "avg_fwd_20d_pct": None}
    assert res["indicators"]["latest"]["ma200"] is None


# ── 4. FastAPI Routes: Auth 403, 404, 422, Cache-Control, GET & POST ─────────


def test_routes_fail_closed_403_and_cache_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _write_synthetic_lake(tmp_path)

    # Unidentified principal in tenant mode -> 403 fail-closed
    client_no_auth = _build_app(monkeypatch, principal_id=None, tenant_mode=True, data_paths=paths)
    resp = client_no_auth.get(f"{API_PREFIX}/603919.SH/ai-draw")
    assert resp.status_code == 403
    assert resp.headers.get("cache-control") == "private, no-store"

    # Disabled user -> 403 fail-closed
    client_disabled = _build_app(
        monkeypatch, principal_id="alice", tenant_mode=False, data_paths=paths, user_disabled=True
    )
    resp_dis = client_disabled.post(f"{API_PREFIX}/603919.SH/ai-draw", json={"lookback": 120})
    assert resp_dis.status_code == 403
    assert resp_dis.headers.get("cache-control") == "private, no-store"


def test_routes_get_post_404_and_422_contracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_data_cache()
    paths = _write_synthetic_lake(tmp_path)
    client = _build_app(monkeypatch, principal_id="alice", data_paths=paths)

    # GET happy path
    resp = client.get(f"{API_PREFIX}/603919.SH/ai-draw?lookback=200&as_of=2025-11-28&layers=all")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "private, no-store"
    body = resp.json()
    assert body["symbol"] == "603919.SH"
    assert body["as_of"] <= "2025-11-28"
    assert body["token_cost"] == 0
    assert len(body["thinking_steps"]) >= 3
    assert len(body["key_levels_summary"]) >= 3

    # POST prompt deterministic filtering ("只看支撑阻力")
    resp_post = client.post(
        f"{API_PREFIX}/603919.SH/ai-draw",
        json={"lookback": 250, "prompt": "只看支撑阻力"},
    )
    assert resp_post.status_code == 200
    assert resp_post.headers.get("cache-control") == "private, no-store"
    post_body = resp_post.json()
    assert post_body["active_layers"] == ["support_resistance"]
    assert len(post_body["support_resistance"]) >= 1
    assert post_body["bos_points"] == []
    assert post_body["fvg_zones"] == []
    assert post_body["order_blocks"] == []
    assert post_body["timing_zones"] == []

    # 404 when symbol does not exist
    resp_404 = client.get(f"{API_PREFIX}/999999.SH/ai-draw")
    assert resp_404.status_code == 404
    assert resp_404.headers.get("cache-control") == "private, no-store"

    # 404 when as_of precedes all bars
    resp_early = client.get(f"{API_PREFIX}/603919.SH/ai-draw?as_of=1995-01-01")
    assert resp_early.status_code == 404

    # 422 on invalid as_of date, invalid layers, invalid lookback, extra POST field
    assert client.get(f"{API_PREFIX}/603919.SH/ai-draw?as_of=2025-02-30").status_code == 422
    assert client.get(f"{API_PREFIX}/603919.SH/ai-draw?layers=bogus").status_code == 422
    assert client.get(f"{API_PREFIX}/603919.SH/ai-draw?lookback=5").status_code == 422
    assert (
        client.post(f"{API_PREFIX}/603919.SH/ai-draw", json={"lookback": True}).status_code == 422
    )
    assert (
        client.post(
            f"{API_PREFIX}/603919.SH/ai-draw", json={"lookback": 100, "unexpected": 1}
        ).status_code
        == 422
    )


def test_missing_symbol_raises_domain_404(tmp_path: Path) -> None:
    paths = _write_synthetic_lake(tmp_path)
    with pytest.raises(SymbolNotFoundError):
        analyze_symbol_kline("888888.SH", data_paths=paths)


# ── 5. Real WorkDisk Integration Tests (603919.SH & 510300.SH) ───────────────


@pytest.mark.skipif(
    not DEFAULT_DATA_PATHS.bars_daily_raw.is_file(),
    reason="WorkDisk bronze lake not mounted in this environment",
)
def test_real_workdisk_603919_and_510300_performance_and_pit() -> None:
    clear_data_cache()

    for idx, sym in enumerate(("603919.SH", "510300.SH", "515080.SH", "000300.SH", "H00922.CSI")):
        t0 = time.perf_counter()
        res = analyze_symbol_kline(sym, lookback=250)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert res["symbol"] == sym
        assert res["bars_count"] == 250
        assert res["token_cost"] == 0
        assert res["latest_close"] > 0.0
        # First cold parquet read from external WorkDisk may incur OS page-cache IO;
        # subsequent symbols and warm re-reads stay strictly under the 300ms budget.
        budget_ms = 1000.0 if idx == 0 else 300.0
        assert elapsed_ms < budget_ms, f"{sym} took {elapsed_ms:.1f}ms (>{budget_ms:.0f}ms budget)"

        if idx == 0:
            t_warm = time.perf_counter()
            analyze_symbol_kline(sym, lookback=250)
            warm_ms = (time.perf_counter() - t_warm) * 1000.0
            assert warm_ms < 300.0, f"{sym} warm read took {warm_ms:.1f}ms (>300ms budget)"

        # Verify coordinates are grounded within realistic bounds of the real series
        series_closes = [v for v in res["indicators"]["series"]["close"] if v is not None]
        lo_bound = min(series_closes) * 0.7
        hi_bound = max(series_closes) * 1.3
        for sr in res["support_resistance"]:
            assert lo_bound <= sr["price"] <= hi_bound
            assert sr["band_low"] <= sr["price"] <= sr["band_high"]

        assert len(res["timing_zones"]) >= 1
        assert len(res["thinking_steps"]) >= 3
        assert len(res["key_levels_summary"]) >= 3
        assert res["accuracy_stats"]["lookback_bars"] >= 250

    # Real WorkDisk historical PIT time-machine check on 603919.SH
    pit_res = analyze_symbol_kline("603919.SH", lookback=250, as_of="2025-12-31")
    assert pit_res["as_of"] <= "2025-12-31"
    assert pit_res["window_end"] <= "2025-12-31"
    assert all(d <= "2025-12-31" for d in pit_res["indicators"]["series"]["dates"])
    assert all(z["end_date"] <= "2025-12-31" for z in pit_res["timing_zones"])
    assert np.isfinite(pit_res["latest_close"])
