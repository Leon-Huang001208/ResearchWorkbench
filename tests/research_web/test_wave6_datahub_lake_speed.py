"""Wave 6 Track G tests: provider splits, SingleflightCache, lake quality/slowlog, and pre-compressed static delivery."""

from __future__ import annotations

import ast
import asyncio
import gzip
import importlib.util
import json
import logging
import os
import random
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import shell_assets, static_delivery
from app.research_web.datahub import providers_akshare, providers_zhiqiu
from app.research_web.datahub.cache_guard import SingleflightCache
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.local_store import quality_and_slowlog

REPO_ROOT = Path(__file__).resolve().parents[2]
DATAHUB_DIR = REPO_ROOT / "app" / "research_web" / "datahub"
WORKDISK_SQLITE = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3")
WORKDISK_PYTHON = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv/bin/python")


# ---------------------------------------------------------------------------
# 1. Split megafiles (<1,000L, zero reverse imports, PR #692 CSI/CNI intact)
# ---------------------------------------------------------------------------


def test_split_provider_line_counts_and_zero_reverse_imports() -> None:
    ak_facade = DATAHUB_DIR / "providers_akshare.py"
    zq_facade = DATAHUB_DIR / "providers_zhiqiu.py"
    assert len(ak_facade.read_text(encoding="utf-8").splitlines()) < 1000
    assert len(zq_facade.read_text(encoding="utf-8").splitlines()) < 1000

    for pkg_name, forbidden in (
        ("akshare_parts", "providers_akshare"),
        ("zhiqiu_parts", "providers_zhiqiu"),
    ):
        pkg_dir = DATAHUB_DIR / pkg_name
        py_files = sorted(pkg_dir.glob("*.py"))
        assert len(py_files) >= 4
        for py_file in py_files:
            src = py_file.read_text(encoding="utf-8")
            assert len(src.splitlines()) < 1000, py_file.name
            tree = ast.parse(src, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        assert forbidden not in alias.name, (py_file.name, alias.name)
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    assert forbidden not in mod, (py_file.name, mod)
                    for alias in node.names:
                        assert alias.name != forbidden, (py_file.name, alias.name)


def test_akshare_split_preserves_pr692_csi_and_cni_fallback(monkeypatch) -> None:
    """PR #692 generalized .SH -> csindex and .SZ -> cnindex fallback stays 100% intact."""
    csi_calls: list[tuple[str, str, str]] = []
    cni_calls: list[tuple[str, str, str]] = []

    def fail_sina(**_kwargs):
        raise RuntimeError("sina_down")

    def fail_em(**_kwargs):
        raise RuntimeError("em_down")

    def fake_csindex(symbol: str, start_date: str, end_date: str):
        csi_calls.append((symbol, start_date, end_date))
        return pd.DataFrame(
            [
                {
                    "日期": "2026-03-02",
                    "开盘": 4000.0,
                    "最高": 4050.0,
                    "最低": 3980.0,
                    "收盘": 4040.0,
                    "涨跌": 40.0,
                    "涨跌幅": 1.0,
                    "成交量": 1200000.0,
                    "成交金额": 250.5,
                }
            ]
        )

    def fake_cni(symbol: str, start_date: str, end_date: str):
        cni_calls.append((symbol, start_date, end_date))
        return pd.DataFrame(
            [
                {
                    "日期": "2026-03-02",
                    "开盘价": 2100.0,
                    "最高价": 2140.0,
                    "最低价": 2090.0,
                    "收盘价": 2130.0,
                    "涨跌幅": 0.0143,
                    "成交量": 800000.0,
                    "成交额": 110.2,
                }
            ]
        )

    fake_ak = SimpleNamespace(
        stock_zh_index_daily=fail_sina,
        stock_zh_index_daily_em=fail_em,
        index_hist_csindex=fake_csindex,
        index_hist_cni=fake_cni,
    )
    monkeypatch.setitem(sys.modules, "akshare", fake_ak)
    monkeypatch.setattr(providers_akshare, "_sina_index_daily", lambda *_a, **_k: None)

    q_sh = BusinessQuery(
        capability="market_bars",
        source="akshare",
        parameters={
            "asset": "000300.SH",
            "asset_type": "index",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2026-03-01",
            "end_date": "2026-03-05",
        },
    )
    res_sh = providers_akshare.invoke_public(q_sh)
    assert res_sh.status == "complete"
    assert res_sh.metadata["upstream_id"] == "csindex"
    assert csi_calls == [("000300", "20260301", "20260305")]
    assert res_sh.rows[0]["close"] == 4040.0
    assert res_sh.rows[0]["turnover"] == pytest.approx(250.5 * 1e8)

    q_sz = BusinessQuery(
        capability="market_bars",
        source="akshare",
        parameters={
            "asset": "399006.SZ",
            "asset_type": "index",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2026-03-01",
            "end_date": "2026-03-05",
        },
    )
    res_sz = providers_akshare.invoke_public(q_sz)
    assert res_sz.status == "complete"
    assert res_sz.metadata["upstream_id"] == "cnindex"
    assert cni_calls == [("399006", "20260301", "20260305")]
    assert res_sz.rows[0]["close"] == 2130.0
    assert res_sz.rows[0]["change_pct"] == pytest.approx(1.43)


def test_zhiqiu_facade_exports_and_normalizer_parity() -> None:
    assert "zhiqiu_reports" in providers_zhiqiu.ZHIQIU_SOURCES
    assert hasattr(providers_zhiqiu, "ZhiqiuAccountPool")
    rows = providers_zhiqiu._normalize_report_rows(
        {"reports": [{"id": "r1", "title": "<b>宏观周报</b>", "brokerName": "中金"}]},
        5,
    )
    assert len(rows) == 1
    assert rows[0]["title"] == "宏观周报"
    assert rows[0]["org"] == "中金"


# ---------------------------------------------------------------------------
# 2. Singleflight + Negative Cache + Jittered TTL Guard
# ---------------------------------------------------------------------------


def test_singleflight_cache_coalesces_concurrent_threads() -> None:
    cache: SingleflightCache[dict[str, int]] = SingleflightCache(
        name="test-sf",
        default_ttl=60.0,
        jitter_ratio=0.0,
    )
    calls = 0
    calls_lock = threading.Lock()
    gate = threading.Event()

    def slow_loader() -> dict[str, int]:
        nonlocal calls
        with calls_lock:
            calls += 1
        gate.wait(timeout=2.0)
        return {"value": 42}

    results: list[dict[str, int]] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(cache.get_or_load("hot:000300.SH", slow_loader))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    time.sleep(0.05)
    gate.set()
    for t in threads:
        t.join(timeout=3.0)

    assert not errors
    assert calls == 1
    assert len(results) == 12
    assert all(r == {"value": 42} for r in results)

    stats = cache.stats()
    assert stats.misses == 1
    assert stats.coalesced == 11
    assert stats.inflight == 0
    assert stats.positive_entries == 1

    # Subsequent call hits cache directly
    assert cache.get_or_load("hot:000300.SH", slow_loader) == {"value": 42}
    assert calls == 1
    assert cache.stats().hits == 1


def test_singleflight_cache_async_coalescing() -> None:
    async def _run() -> None:
        cache: SingleflightCache[str] = SingleflightCache(name="test-async", jitter_ratio=0.0)
        loads = 0

        async def loader() -> str:
            nonlocal loads
            loads += 1
            await asyncio.sleep(0.03)
            return "async-payload"

        out = await asyncio.gather(*(cache.aget_or_load("k1", loader) for _ in range(8)))
        assert loads == 1
        assert out == ["async-payload"] * 8
        stats = cache.stats()
        assert stats.misses == 1
        assert stats.coalesced == 7
        assert stats.inflight == 0

    asyncio.run(_run())


def test_singleflight_negative_cache_isolation_and_jittered_ttl() -> None:
    now = [1000.0]
    cache: SingleflightCache[Any] = SingleflightCache(
        name="test-neg",
        max_entries=4,
        max_negative_entries=3,
        default_ttl=100.0,
        negative_ttl=10.0,
        jitter_ratio=0.15,
        clock=lambda: now[0],
        rng=random.Random(2026),
    )

    # Seed hot positive keys
    for idx in range(4):
        cache.set(f"pos:{idx}", {"id": idx})

    # Flood with negative keys: must be bounded at 3 and NEVER evict positive keys
    missing_loads = 0

    def load_missing() -> Any:
        nonlocal missing_loads
        missing_loads += 1
        return None if missing_loads > 0 else ""

    for idx in range(6):
        assert cache.get_or_load(f"miss:{idx}", load_missing) is None
    assert missing_loads == 6
    assert cache.stats().positive_entries == 4
    assert cache.stats().negative_entries == 3

    # Re-reading cached negative key hits negative cache without invoking loader
    assert cache.get_or_load("miss:5", load_missing) is None
    assert missing_loads == 6
    assert cache.stats().negative_hits == 1

    # Negative key expires after max jittered TTL (10 * 1.15 = 11.5s)
    now[0] += 12.0
    assert cache.get_or_load("miss:5", load_missing) is None
    assert missing_loads == 7

    # Verify ±15% TTL jitter spreads expiry across distinct keys (anti-avalanche)
    expiries = []
    for idx in range(20):
        c2: SingleflightCache[int] = SingleflightCache(
            default_ttl=100.0,
            jitter_ratio=0.15,
            clock=lambda: 0.0,
            rng=random.Random(idx + 1),
        )
        c2.set("k", idx)
        expiries.append(c2._positive["k"].expires_at)
    assert min(expiries) >= 85.0
    assert max(expiries) <= 115.0
    assert len({round(v, 3) for v in expiries}) > 10


def test_singleflight_negative_exceptions_and_error_propagation() -> None:
    cache: SingleflightCache[Any] = SingleflightCache(
        name="test-exc",
        negative_ttl=20.0,
        jitter_ratio=0.0,
    )
    calls = 0

    def raise_not_found() -> Any:
        nonlocal calls
        calls += 1
        raise KeyError("not_found")

    val1 = cache.get_or_load(
        "nf:1",
        raise_not_found,
        negative_exceptions=(KeyError,),
        negative_value="ABSENT",
    )
    val2 = cache.get_or_load(
        "nf:1",
        raise_not_found,
        negative_exceptions=(KeyError,),
        negative_value="ABSENT",
    )
    assert val1 == "ABSENT" and val2 == "ABSENT"
    assert calls == 1
    assert cache.stats().negative_hits == 1

    # Unhandled exception propagates and does not stick in inflight
    with pytest.raises(RuntimeError, match="boom"):
        cache.get_or_load("err:1", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert cache.stats().errors == 1
    assert cache.stats().inflight == 0


# ---------------------------------------------------------------------------
# 3. Lake Data Quality Scorecard & >50ms Slow-Query Logger (ZERO pydantic!)
# ---------------------------------------------------------------------------


def test_quality_and_slowlog_zero_pydantic_in_isolated_subprocess() -> None:
    """Verify quality_and_slowlog imports cleanly without pydantic (including WorkDisk Python)."""
    mod_path = REPO_ROOT / "app" / "research_web" / "local_store" / "quality_and_slowlog.py"
    code = (
        "import importlib.util, sys; "
        f"spec = importlib.util.spec_from_file_location('quality_and_slowlog', {str(mod_path)!r}); "
        "mod = importlib.util.module_from_spec(spec); "
        "sys.modules['quality_and_slowlog'] = mod; "
        "spec.loader.exec_module(mod); "
        "assert 'pydantic' not in sys.modules, 'pydantic_leaked'; "
        "print('OK_ZERO_PYDANTIC')"
    )
    pythons = [Path(sys.executable)]
    if WORKDISK_PYTHON.is_file():
        pythons.append(WORKDISK_PYTHON)
    for py in pythons:
        proc = subprocess.run(
            [str(py), "-c", code],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        assert proc.returncode == 0, (str(py), proc.stderr, proc.stdout)
        assert "OK_ZERO_PYDANTIC" in proc.stdout


def test_slow_query_timer_logs_warning_above_50ms_and_collects_stats(caplog) -> None:
    collector = quality_and_slowlog.SlowQueryCollector(max_records=16)
    ticks = iter([10.000, 10.012, 20.000, 20.085])

    with caplog.at_level(logging.WARNING, logger=quality_and_slowlog.__name__):
        with quality_and_slowlog.SlowQueryTimer(
            "fast_lookup",
            sql="SELECT * FROM dim_assets LIMIT 5",
            threshold_ms=50.0,
            collector=collector,
            clock=lambda: next(ticks),
        ) as t_fast:
            t_fast.set_row_count(5)

        with quality_and_slowlog.SlowQueryTimer(
            "slow_scan",
            sql="SELECT * FROM bars_daily_raw ORDER BY trade_date DESC",
            threshold_ms=50.0,
            collector=collector,
            clock=lambda: next(ticks),
        ) as t_slow:
            t_slow.set_row_count(1000)

    assert t_fast.elapsed_ms == pytest.approx(12.0, abs=0.1)
    assert t_slow.elapsed_ms == pytest.approx(85.0, abs=0.1)
    assert collector.total_count == 2
    assert collector.slow_count == 1
    assert any(
        "local_store_slow_query" in rec.message and "slow_scan" in rec.message
        for rec in caplog.records
    )
    assert not any("fast_lookup" in rec.message for rec in caplog.records)
    snap = collector.snapshot()
    assert snap["slow_queries"] == 1
    assert snap["p95_ms"] >= 12.0


def test_sqlite_quality_scorecard_and_safe_maintenance_on_synthetic_lake(tmp_path: Path) -> None:
    db_path = tmp_path / "synthetic_lake.sqlite3"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE dim_assets (asset_id TEXT PRIMARY KEY, name TEXT, updated_at TEXT)"
        )
        conn.execute(
            "CREATE TABLE bars_daily_raw (asset_id TEXT, trade_date TEXT, open REAL, close REAL)"
        )
        conn.execute("CREATE INDEX idx_bars_date ON bars_daily_raw(trade_date)")
        conn.execute("CREATE TABLE dq_quarantine (id INTEGER PRIMARY KEY, reason TEXT)")
        conn.execute("CREATE TABLE sync_gaps (id INTEGER PRIMARY KEY, status TEXT)")

        conn.executemany(
            "INSERT INTO dim_assets VALUES (?, ?, ?)",
            [
                ("600519.SH", "贵州茅台", "2026-12-30"),
                ("000001.SZ", "平安银行", "2026-12-30"),
            ],
        )
        conn.executemany(
            "INSERT INTO bars_daily_raw VALUES (?, ?, ?, ?)",
            [
                ("600519.SH", "2026-12-29", 1500.0, 1510.0),
                ("600519.SH", "2026-12-30", 1512.0, 1525.0),
                ("000001.SZ", "2026-12-30", 11.2, 11.5),
            ],
        )
        conn.execute("INSERT INTO sync_gaps VALUES (1, 'resolved')")
        conn.commit()
    finally:
        conn.close()

    collector = quality_and_slowlog.SlowQueryCollector()
    scorecard = quality_and_slowlog.compute_lake_quality_scorecard(
        db_path,
        expected_tables=("dim_assets", "bars_daily_raw", "dq_quarantine", "sync_gaps"),
        reference_date=date(2026, 12, 31),
        collector=collector,
    )
    assert scorecard.status == "ok"
    assert scorecard.engine == "sqlite"
    assert scorecard.coverage_score == 100.0
    assert scorecard.freshness_score == 100.0
    assert scorecard.completeness_score == 100.0
    assert scorecard.overall_score == 100.0
    assert scorecard.grade == "A"
    assert scorecard.quarantine_rows == 0
    assert scorecard.open_sync_gaps == 0
    assert "grade=A" in quality_and_slowlog.format_scorecard_summary(scorecard)

    # Safe PRAGMA optimize & PASSIVE WAL checkpoint on synthetic DB
    opt = quality_and_slowlog.run_sqlite_optimize(db_path, collector=collector)
    assert opt["executed"] is True
    ckpt = quality_and_slowlog.run_wal_checkpoint(db_path, mode="PASSIVE", collector=collector)
    assert ckpt.mode == "PASSIVE"
    assert ckpt.dry_run is False

    # WorkDisk write guard refuses mutating real WorkDisk without explicit opt-in
    if WORKDISK_SQLITE.is_file():
        with pytest.raises(PermissionError, match="workdisk_write_requires_explicit_opt_in"):
            quality_and_slowlog.run_sqlite_optimize(WORKDISK_SQLITE)
        with pytest.raises(PermissionError, match="workdisk_write_requires_explicit_opt_in"):
            quality_and_slowlog.run_wal_checkpoint(WORKDISK_SQLITE)

        # Read-only scorecard against real WorkDisk lake completes quickly and safely
        wd_card = quality_and_slowlog.compute_lake_quality_scorecard(
            WORKDISK_SQLITE,
            expected_tables=("dim_assets", "bars_daily_raw", "trading_calendar", "sync_watermarks"),
        )
        assert wd_card.status == "ok"
        assert wd_card.present_table_count == 4
        assert wd_card.non_empty_table_count >= 3
        assert wd_card.elapsed_ms < 5000.0


# ---------------------------------------------------------------------------
# 4. Pre-compressed .br / .gz Static Delivery + dev_preview build-ui integration
# ---------------------------------------------------------------------------


def test_accept_encoding_negotiation_and_precompressed_serving(tmp_path: Path) -> None:
    assert static_delivery.negotiate_encoding("gzip, deflate, br", ("br", "gzip")) == "br"
    assert static_delivery.negotiate_encoding("br;q=0.5, gzip;q=0.9", ("br", "gzip")) == "gzip"
    assert static_delivery.negotiate_encoding("br;q=0, gzip;q=1.0", ("br", "gzip")) == "gzip"
    assert static_delivery.negotiate_encoding("identity", ("br", "gzip")) is None
    assert static_delivery.negotiate_encoding(None, ("br", "gzip")) is None

    # Build a valid shell-dist bundle and pre-compress into an external mirror dir
    component = tmp_path / "app" / "research_web"
    source = component / shell_assets.SHELL_FRONTEND
    (source / "src").mkdir(parents=True)
    (source / "package.json").write_text('{"name":"rwb-ui-shell"}', encoding="utf-8")
    (source / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (source / "src" / "entry.tsx").write_text("export const x = 1;\n", encoding="utf-8")

    assets = component / shell_assets.SHELL_ASSET_PATH
    chunks = assets / shell_assets.SHELL_CHUNKS_DIR
    chunks.mkdir(parents=True)
    large_js = "export const payload = '" + ("research_workbench_" * 200) + "';\n"
    large_css = ".rwb-shell-root { color: var(--text); }\n" * 80
    (assets / "shell.js").write_text(large_js, encoding="utf-8")
    (assets / "shell.css").write_text(large_css, encoding="utf-8")
    (assets / "THIRD_PARTY_LICENSES.md").write_text("# tiny\n", encoding="utf-8")
    (chunks / "ws-reports-AbC123_x.js").write_text(large_js, encoding="utf-8")
    manifest = shell_assets.shell_build_manifest(source, assets)
    (assets / shell_assets.SHELL_MANIFEST).write_text(
        json.dumps(manifest, sort_keys=True), encoding="utf-8"
    )

    sidecar_dir = tmp_path / "shell-dist-compressed"
    summary = static_delivery.precompress_directory(
        assets,
        output_dir=sidecar_dir,
        min_bytes=static_delivery.MIN_PRECOMPRESS_BYTES,
    )
    # 3 files >= 1 KiB (shell.js, shell.css, ws-reports chunk); small files skipped
    assert summary.gz_written == 3
    assert summary.bytes_gz < summary.bytes_original * 0.3
    assert (sidecar_dir / "shell.js.gz").is_file()
    assert (sidecar_dir / "chunks" / "ws-reports-AbC123_x.js.gz").is_file()
    assert not (sidecar_dir / "THIRD_PARTY_LICENSES.md.gz").exists()

    # CRITICAL: shell-dist itself stays untouched and passes shell_assets_root() verification!
    assert shell_assets.shell_assets_root(component) == assets

    # Verify zero-CPU serving via PrecompressedStaticFiles & build_precompressed_file_response
    app = FastAPI()
    app.mount(
        "/precompressed",
        static_delivery.PrecompressedStaticFiles(directory=assets, sidecar_root=sidecar_dir),
        name="precompressed",
    )

    @app.get("/direct/shell.js")
    async def direct_shell(accept_encoding: str | None = None):
        return static_delivery.build_precompressed_file_response(
            assets / "shell.js",
            accept_encoding,
            source_root=assets,
            sidecar_root=sidecar_dir,
            headers={"Cache-Control": "no-store"},
        )

    client = TestClient(app)
    resp_gz = client.get("/precompressed/shell.js", headers={"Accept-Encoding": "gzip"})
    assert resp_gz.status_code == 200
    assert resp_gz.headers.get("content-encoding") == "gzip"
    assert "accept-encoding" in (resp_gz.headers.get("vary") or "").lower()
    assert "javascript" in (resp_gz.headers.get("content-type") or "")
    assert resp_gz.text == large_js

    # Also verify synthetic .br sidecar takes precedence over .gz when client sends br
    br_file = sidecar_dir / "shell.js.br"
    br_file.write_bytes(b"synthetic-brotli-payload")
    res_br = static_delivery.resolve_precompressed_asset(
        assets / "shell.js",
        "gzip, br",
        source_root=assets,
        sidecar_root=sidecar_dir,
    )
    assert res_br.encoding == "br"
    assert res_br.path == br_file

    # Stale sidecar (older mtime than original) is ignored automatically
    stale_ns = (assets / "shell.js").stat().st_mtime_ns - 10_000_000_000
    os.utime(br_file, ns=(stale_ns, stale_ns))
    res_fallback = static_delivery.resolve_precompressed_asset(
        assets / "shell.js",
        "gzip, br",
        source_root=assets,
        sidecar_root=sidecar_dir,
    )
    assert res_fallback.encoding == "gzip"

    # Symlink sidecar is rejected
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET", encoding="utf-8")
    br_file.unlink()
    br_file.symlink_to(secret)
    res_nosym = static_delivery.resolve_precompressed_asset(
        assets / "shell.js",
        "br",
        source_root=assets,
        sidecar_root=sidecar_dir,
    )
    assert res_nosym.encoding is None
    assert res_nosym.path == assets / "shell.js"

    # Direct FileResponse helper preserves caller headers and decompresses identically
    direct_resp = client.get("/direct/shell.js", params={"accept_encoding": "gzip"})
    assert direct_resp.status_code == 200
    assert direct_resp.headers.get("content-encoding") == "gzip"
    assert direct_resp.headers.get("cache-control") == "no-store"
    assert gzip.decompress((sidecar_dir / "shell.js.gz").read_bytes()).decode("utf-8") == large_js


def test_dev_preview_build_ui_cli_exposes_precompress_flags() -> None:
    spec = importlib.util.spec_from_file_location(
        "dev_preview_mod", REPO_ROOT / "scripts" / "dev_preview.py"
    )
    assert spec is not None and spec.loader is not None
    dev_preview = importlib.util.module_from_spec(spec)
    sys.modules["dev_preview_mod"] = dev_preview
    spec.loader.exec_module(dev_preview)

    parser = dev_preview._build_parser()
    parsed = parser.parse_args(["build-ui", "--precompress", "--precompress-dir", "/tmp/rwb-comp"])
    assert parsed.command == "build-ui"
    assert parsed.precompress is True
    assert parsed.precompress_dir == "/tmp/rwb-comp"
