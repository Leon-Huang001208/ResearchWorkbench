"""Tests for Wave 2+3 Track A: WorkDisk Local Report Catalog/Import API + M5 Auto-ETF Backtest."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.research_rsi import (
    backtest,
    etf_backtest_builder,
    local_catalog,
    simulation,
    sources,
)
from app.research_web.research_rsi.account_verifier import (
    EXPECTED_WORKDISK_UUID,
    SOURCE_PIT_LAKE_REPLAY,
    WorkDiskAccountVerifier,
    build_default_account_verifier,
    write_account_receipt_json,
)
from app.research_web.research_rsi.contracts import digest as rsi_digest
from app.research_web.store import Store, StoreError

DRAFTS = "/api/research/research-drafts"


def _make_pdf_bytes(*pages_text: str) -> bytes:
    """Build a valid multi-page PDF in memory using reportlab."""
    from reportlab.pdfgen.canvas import Canvas

    buf = BytesIO()
    pdf = Canvas(buf)
    for text in pages_text:
        y = 750
        for line in text.splitlines() or [""]:
            pdf.drawString(50, y, line)
            y -= 16
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def _create_rich_pit_lake(
    db_path: Path,
    *,
    include_index_bars: bool = True,
    include_adj_div_for_510880: bool = False,
) -> Path:
    """Create a realistic offline PIT SQLite fixture covering clean ETF, reverse-split ETF,
    unlisted/suspended/limit-locked dates, and optional exact benchmark index bars."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT,
            exchange TEXT,
            list_date TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            asset_type TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            pct_chg REAL,
            available_at TEXT,
            pit_basis TEXT,
            source TEXT
        );
        CREATE TABLE fund_records_pit (
            symbol TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT,
            pit_basis TEXT,
            record_type TEXT,
            item_key TEXT,
            unit_nav REAL,
            acc_nav REAL,
            source TEXT
        );
        CREATE TABLE adjustment_factors (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            ex_div_date TEXT,
            div_cash_ps REAL,
            split_ratio REAL,
            available_at TEXT,
            source TEXT
        );
        CREATE TABLE trading_calendar (
            market TEXT,
            trade_date TEXT,
            is_trading_day INTEGER
        );
        CREATE TABLE index_daily_bars (
            symbol TEXT NOT NULL,
            name TEXT,
            kind TEXT,
            trade_date TEXT NOT NULL,
            available_at TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            amount REAL,
            pct_chg REAL,
            source TEXT
        );
        """)

    # list_date intentionally NULL to mirror real WorkDisk PIT lake.
    conn.executemany(
        "INSERT INTO dim_assets VALUES (?, ?, ?, 'etf', 'SH', NULL)",
        [
            ("515080.SH", "515080", "中证红利ETF招商"),
            ("510880.SH", "510880", "红利ETF华泰柏瑞"),
            ("512890.SH", "512890", "红利低波ETF华泰柏瑞"),
        ],
    )

    # CN trading calendar covering 2024-09 .. 2025-02
    cal_days = [
        ("2024-09-30", 1),
        ("2024-10-08", 1),
        ("2024-10-31", 1),
        ("2024-11-01", 1),
        ("2024-11-15", 1),
        ("2024-11-29", 1),
        ("2024-12-02", 1),
        ("2024-12-16", 1),
        ("2024-12-31", 1),
        ("2025-01-01", 0),
        ("2025-01-02", 1),
        ("2025-01-15", 1),
        ("2025-01-27", 1),
    ]
    conn.executemany("INSERT INTO trading_calendar VALUES ('CN', ?, ?)", cal_days)

    # 515080.SH: clean unsplit ETF listed 2024-10-08 (so 2024-09-30 signal fills on 2024-10-08).
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("515080.SH", "2024-10-08", 1.50, 1.54, 1.49, 1.52, 2000000.0, 1.2, "2024-10-08"),
            ("515080.SH", "2024-10-31", 1.53, 1.56, 1.52, 1.55, 2100000.0, 0.8, "2024-10-31"),
            ("515080.SH", "2024-11-01", 1.55, 1.58, 1.54, 1.56, 1900000.0, 0.6, "2024-11-01"),
            ("515080.SH", "2024-11-15", 1.50, 1.53, 1.49, 1.51, 1800000.0, -0.5, "2024-11-15"),
            ("515080.SH", "2024-11-29", 1.54, 1.57, 1.53, 1.56, 2050000.0, 0.9, "2024-11-29"),
            ("515080.SH", "2024-12-02", 1.56, 1.60, 1.55, 1.58, 2200000.0, 1.3, "2024-12-02"),
            ("515080.SH", "2024-12-16", 1.56, 1.59, 1.55, 1.57, 1750000.0, -0.2, "2024-12-16"),
            ("515080.SH", "2024-12-31", 1.58, 1.62, 1.57, 1.60, 2300000.0, 1.1, "2024-12-31"),
            ("515080.SH", "2025-01-02", 1.60, 1.64, 1.59, 1.62, 2400000.0, 1.25, "2025-01-02"),
            ("515080.SH", "2025-01-15", 1.61, 1.63, 1.60, 1.62, 2100000.0, 0.0, "2025-01-15"),
            ("515080.SH", "2025-01-27", 1.63, 1.67, 1.62, 1.65, 2500000.0, 1.85, "2025-01-27"),
        ],
    )
    # 515080.SH clean unsplit NAVs: two exact dividends: 0.06 on 2024-11-15, 0.03 on 2024-12-16.
    conn.executemany(
        "INSERT INTO fund_records_pit VALUES (?, ?, ?, 'official_release', 'nav', 'default', ?, ?, 'pit_fixture')",
        [
            ("515080.SH", "2024-10-08", "2024-10-08", 1.5200, 1.5200),
            ("515080.SH", "2024-10-31", "2024-10-31", 1.5500, 1.5500),
            ("515080.SH", "2024-11-01", "2024-11-01", 1.5600, 1.5600),
            ("515080.SH", "2024-11-15", "2024-11-15", 1.5100, 1.5700),  # +0.06 div
            ("515080.SH", "2024-11-29", "2024-11-29", 1.5600, 1.6200),
            ("515080.SH", "2024-12-02", "2024-12-02", 1.5800, 1.6400),
            ("515080.SH", "2024-12-16", "2024-12-16", 1.5700, 1.6600),  # +0.03 div
            ("515080.SH", "2024-12-31", "2024-12-31", 1.6000, 1.6900),
            ("515080.SH", "2025-01-02", "2025-01-02", 1.6200, 1.7100),
            ("515080.SH", "2025-01-27", "2025-01-27", 1.6500, 1.7400),
        ],
    )

    # 510880.SH: reverse-split ETF (acc_nav < unit_nav, slope ~0.6555 like real 510880.SH).
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("510880.SH", "2024-11-01", 3.10, 3.15, 3.08, 3.12, 1500000.0, 0.5, "2024-11-01"),
            ("510880.SH", "2024-11-29", 3.15, 3.20, 3.14, 3.18, 1600000.0, 0.7, "2024-11-29"),
            ("510880.SH", "2024-12-02", 3.18, 3.22, 3.16, 3.20, 1700000.0, 0.6, "2024-12-02"),
            ("510880.SH", "2024-12-31", 3.24, 3.28, 3.22, 3.26, 1800000.0, 0.9, "2024-12-31"),
            ("510880.SH", "2025-01-02", 3.25, 3.30, 3.23, 3.27, 1900000.0, 0.3, "2025-01-02"),
            ("510880.SH", "2025-01-27", 3.08, 3.12, 3.06, 3.10, 2100000.0, 1.2, "2025-01-27"),
        ],
    )
    conn.executemany(
        "INSERT INTO fund_records_pit VALUES (?, ?, ?, 'official_release', 'nav', 'default', ?, ?, 'pit_fixture')",
        [
            ("510880.SH", "2024-11-01", "2024-11-01", 3.1200, 2.8905),
            ("510880.SH", "2024-11-29", "2024-11-29", 3.1800, 2.9298),
            ("510880.SH", "2024-12-02", "2024-12-02", 3.2000, 2.9429),
            ("510880.SH", "2024-12-31", "2024-12-31", 3.2600, 2.9822),
            ("510880.SH", "2025-01-02", "2025-01-02", 3.2699, 2.9887),
            ("510880.SH", "2025-01-15", "2025-01-15", 3.1796, 2.9295),
            ("510880.SH", "2025-01-27", "2025-01-27", 3.1038, 2.9729),
        ],
    )
    if include_adj_div_for_510880:
        conn.execute(
            "INSERT INTO adjustment_factors VALUES ('510880.SH', '2025-01-15', '2025-01-15', 0.142, 0.6555, '2025-01-15', 'pit_fixture')"
        )

    # 512890.SH: listed late on 2024-11-01 (so 2024-10-08 is unlisted!),
    # suspended on 2024-11-01 (volume=0), limit-locked on 2024-12-02 (pct_chg=10.0),
    # normal tradable on 2025-01-02!
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, 'etf', ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'pit_fixture')",
        [
            ("512890.SH", "2024-11-01", 1.10, 1.10, 1.10, 1.10, 0.0, 0.0, "2024-11-01"),
            ("512890.SH", "2024-11-29", 1.12, 1.14, 1.11, 1.13, 800000.0, 0.5, "2024-11-29"),
            ("512890.SH", "2024-12-02", 1.24, 1.24, 1.24, 1.24, 900000.0, 10.0, "2024-12-02"),
            ("512890.SH", "2024-12-31", 1.20, 1.22, 1.19, 1.21, 950000.0, -0.4, "2024-12-31"),
            ("512890.SH", "2025-01-02", 1.21, 1.24, 1.20, 1.22, 1000000.0, 0.8, "2025-01-02"),
            ("512890.SH", "2025-01-27", 1.25, 1.28, 1.24, 1.26, 1100000.0, 1.5, "2025-01-27"),
        ],
    )

    if include_index_bars:
        conn.executemany(
            "INSERT INTO index_daily_bars VALUES ('H00922.CSI', '中证红利全收益', 'index', ?, ?, ?, ?, ?, ?, 0, 0, ?, 'pit_fixture')",
            [
                ("2024-09-30", "2024-09-30", 9900.0, 10050.0, 9880.0, 10000.0, 1.0),
                ("2024-10-31", "2024-10-31", 10150.0, 10250.0, 10100.0, 10200.0, 2.0),
                ("2024-11-29", "2024-11-29", 10300.0, 10450.0, 10280.0, 10404.0, 2.0),
                ("2024-12-31", "2024-12-31", 10500.0, 10650.0, 10480.0, 10612.08, 2.0),
                ("2025-01-27", "2025-01-27", 10700.0, 10850.0, 10680.0, 10824.32, 2.0),
            ],
        )

    conn.commit()
    conn.close()
    return db_path


def _seed_approved_real_draft(
    store: Store,
    owner: str,
    raw_pdf: bytes,
    *,
    periods: list[dict],
    market: str = "H00922.CSI",
) -> tuple[str, str]:
    """Seed an owner-scoped real draft with an approved `decide` -> `reproduce` chain."""
    saved = sources.save_upload(store, owner, "gf-pb-timing.pdf", raw_pdf)
    sha = saved["upload"]["sha256"]
    draft_id = "draft-real-m5"
    with store.write_lock:
        store.data.setdefault("research_drafts", {})[owner] = {
            "items": {
                draft_id: {
                    "id": draft_id,
                    "source_id": f"upload:{sha}",
                    "version": sha,
                    "generation": 0,
                    "question": "中证红利 PB 分位 ETF 自动回测",
                    "as_of": "2025-01-31",
                }
            },
            "requests": {},
        }
        records = [
            {
                "id": "run1",
                "action": "reproduce",
                "actor": owner,
                "created_at": "2025-01-28T01:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [],
                "as_of": "2025-01-31",
                "question": "中证红利 PB 分位 ETF 自动回测",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "variant": "original",
                    "sample_use": "holdout",
                    "parameters": {"market": market, "months": 60, "threshold": 0.8},
                    "periods": periods,
                },
            },
            {
                "id": "rev1",
                "action": "review",
                "actor": "bob",
                "created_at": "2025-01-28T02:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["run1"],
                "as_of": "2025-01-31",
                "question": "中证红利 PB 分位 ETF 自动回测",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "run_id": "run1",
                    "conclusion": "pass",
                },
            },
            {
                "id": "dec1",
                "action": "decide",
                "actor": owner,
                "created_at": "2025-01-28T03:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": ["rev1"],
                "as_of": "2025-01-31",
                "question": "中证红利 PB 分位 ETF 自动回测",
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "decision": "approve",
                    "run_id": "run1",
                    "review_id": "rev1",
                },
            },
        ]
        store.data.setdefault("research_rsi", {})[owner] = {
            draft_id: {"records": records, "requests": {}, "bytes": 4096}
        }
        store.save()
    return draft_id, "dec1"


def _build_test_app(
    tmp_path: Path,
    monkeypatch,
    *,
    lake_db_path: Path | None = None,
    catalog_roots=None,
    principal_id: str = "alice",
) -> tuple[TestClient, Store]:
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    store = Store(tmp_path / "store")
    store.save()
    if lake_db_path is not None:
        store.rsi_verify_account = build_default_account_verifier(store, lake_db_path=lake_db_path)
    if catalog_roots is not None:
        store.rsi_local_catalog_roots = catalog_roots
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    app.state.report_principal_resolver = (
        (lambda request: {"principal_id": principal_id}) if principal_id else None
    )

    @app.exception_handler(StoreError)
    async def handle_store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    return TestClient(app), store


def _ok(resp, expected=200):
    assert resp.status_code == expected, resp.text[:500]
    return resp.json()


# ======================================================================
# 1. Local Catalog & Import API + A10 Isolation
# ======================================================================


def test_local_catalog_list_filter_import_and_a10_account_isolation(tmp_path, monkeypatch):
    archive_root = tmp_path / "crawlers-zq-archive-20261127" / "pdfs"
    inbox_root = tmp_path / "knowledge-inbox"
    gf_dir = archive_root / "广发证券"
    gtja_dir = archive_root / "国泰海通"
    gf_dir.mkdir(parents=True)
    gtja_dir.mkdir(parents=True)
    inbox_root.mkdir(parents=True)

    pdf_gf = _make_pdf_bytes("广发红利专题：中证红利全收益与港股机会", "第二页结论")
    pdf_gtja = _make_pdf_bytes("国泰海通红利风格择时周报", "七因子打分 0.86")
    pdf_inbox = _make_pdf_bytes("Knowledge inbox index note")

    gf_name = "广发证券-主战场之外的“预备役”：如何看待当前红利&港股的机会？-2026-08-02.pdf"
    gtja_name = "国泰海通_金融工程周报_红利风格择时周报（0720-0724）_20260728.pdf"
    gf_file = gf_dir / gf_name
    gtja_file = gtja_dir / gtja_name
    inbox_file = inbox_root / "INDEX.pdf"
    gf_file.write_bytes(pdf_gf)
    gtja_file.write_bytes(pdf_gtja)
    inbox_file.write_bytes(pdf_inbox)
    gf_before = gf_file.read_bytes()

    api, store = _build_test_app(
        tmp_path,
        monkeypatch,
        catalog_roots=[("archive", archive_root), ("inbox", inbox_root)],
    )

    with api:
        resp = api.get(f"{DRAFTS}/local-catalog")
        assert "no-store" in resp.headers["cache-control"]
        data = _ok(resp)
        assert data["available"] is True
        assert set(data["brokers"]) == {"广发证券", "国泰海通", "knowledge-inbox"}
        assert len(data["items"]) == 3
        assert all(item["imported"] is False for item in data["items"])

        # Filter by broker and keyword q.
        filtered = _ok(
            api.get(f"{DRAFTS}/local-catalog", params={"broker": "国泰海通", "q": "择时"})
        )
        assert len(filtered["items"]) == 1
        target_rel = filtered["items"][0]["rel_path"]
        assert target_rel == f"archive/国泰海通/{gtja_name}"

        # Alice imports GF PDF (with Chinese punctuation & &) -> 201 identical to POST /uploads.
        gf_rel = f"archive/广发证券/{gf_name}"
        imp_resp = api.post(f"{DRAFTS}/local-catalog/import", json={"rel_path": gf_rel})
        assert "no-store" in imp_resp.headers["cache-control"]
        imported = _ok(imp_resp, 201)
        expected_sha = hashlib.sha256(pdf_gf).hexdigest()
        assert imported["source"]["source_id"] == f"upload:{expected_sha}"
        assert imported["source"]["version"] == expected_sha
        assert imported["upload"]["owner"] == "alice"
        assert imported["upload"]["sha256"] == expected_sha
        assert imported["upload"]["size_bytes"] == len(pdf_gf)
        # Source PDF on catalog root was NEVER mutated.
        assert gf_file.read_bytes() == gf_before

        # Alice now sees imported=True ONLY for GF PDF.
        alice_cat = _ok(api.get(f"{DRAFTS}/local-catalog"))
        by_rel = {i["rel_path"]: i for i in alice_cat["items"]}
        assert by_rel[gf_rel]["imported"] is True
        assert by_rel[target_rel]["imported"] is False

        # Alice creates a real draft on the imported PDF.
        draft = _ok(
            api.post(
                DRAFTS,
                json={
                    "source_id": f"upload:{expected_sha}",
                    "version": expected_sha,
                    "question": "核验本地导入研报",
                    "as_of": "2026-12-30",
                    "request_id": "alice-import-draft-1",
                },
            ),
            201,
        )

        # Bob sees imported=False (A10 isolation) and cannot preview Alice's upload.
        api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
        bob_cat = _ok(api.get(f"{DRAFTS}/local-catalog"))
        assert {i["rel_path"]: i["imported"] for i in bob_cat["items"]}[gf_rel] is False
        assert api.get(imported["source"]["href"]).status_code == 403

        # A10: Alice cannot assign Bob as reviewer before Bob independently imports the PDF.
        api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}
        assert (
            api.post(
                f"{DRAFTS}/{draft['id']}/rsi",
                json={
                    "action": "assign_review",
                    "expected_revision": 0,
                    "request_id": "a10-before-bob-import",
                    "payload": {"reviewer_id": "bob", "expires_at": "2099-12-31T00:00:00+00:00"},
                },
            ).status_code
            == 403
        )

        # Bob independently imports the same PDF -> isolated copy & receipt, then A10 succeeds!
        api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
        bob_imp = _ok(api.post(f"{DRAFTS}/local-catalog/import", json={"rel_path": gf_rel}), 201)
        assert bob_imp["upload"]["owner"] == "bob"
        assert bob_imp["upload"]["sha256"] == expected_sha
        reloaded = Store(store.root)
        assert (
            reloaded.data["research_rsi_uploads"]["alice"][expected_sha]["path"]
            != reloaded.data["research_rsi_uploads"]["bob"][expected_sha]["path"]
        )

        api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}
        assigned = _ok(
            api.post(
                f"{DRAFTS}/{draft['id']}/rsi",
                json={
                    "action": "assign_review",
                    "expected_revision": 0,
                    "request_id": "a10-after-bob-import",
                    "payload": {"reviewer_id": "bob", "expires_at": "2099-12-31T00:00:00+00:00"},
                },
            )
        )
        assert assigned["records"][-1]["result"]["reviewer_id"] == "bob"


def test_local_catalog_security_rejects_symlinks_traversal_bad_files_and_local_primary(
    tmp_path, monkeypatch
):
    archive_root = tmp_path / "archive"
    broker_dir = archive_root / "招商证券"
    broker_dir.mkdir(parents=True)
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(_make_pdf_bytes("Secret outside catalog"))

    # Create valid PDF, symlink PDF, symlink directory, non-PDF, bad header PDF, empty PDF.
    good_pdf = _make_pdf_bytes("Legit report")
    (broker_dir / "good.pdf").write_bytes(good_pdf)
    os.symlink(outside, broker_dir / "sym.pdf")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "escape.pdf").write_bytes(good_pdf)
    os.symlink(outside_dir, archive_root / "symdir")
    (broker_dir / "notes.txt").write_text("not a pdf", encoding="utf-8")
    (broker_dir / "fake.pdf").write_bytes(b"NOT-A-PDF-HEADER")
    (broker_dir / "empty.pdf").write_bytes(b"")

    api, _ = _build_test_app(
        tmp_path,
        monkeypatch,
        catalog_roots=[("archive", archive_root)],
    )

    with api:
        # List skips symlinks, non-PDFs, empty files.
        listed = _ok(api.get(f"{DRAFTS}/local-catalog"))
        rels = [i["rel_path"] for i in listed["items"]]
        assert "archive/招商证券/good.pdf" in rels
        assert "archive/招商证券/sym.pdf" not in rels
        assert "archive/symdir/escape.pdf" not in rels
        assert "archive/招商证券/notes.txt" not in rels
        assert "archive/招商证券/empty.pdf" not in rels

        # Import fails closed on symlinks (file & parent dir).
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/sym.pdf"}
            ).status_code
            == 403
        )
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/symdir/escape.pdf"}
            ).status_code
            == 403
        )

        # Traversal, backslash, absolute path, unknown root prefix -> 422.
        for bad_rel in (
            "archive/../../secret.pdf",
            "archive/招商证券/../secret.pdf",
            "/etc/passwd",
            "archive\\招商证券\\good.pdf",
            "unknown/good.pdf",
        ):
            assert (
                api.post(f"{DRAFTS}/local-catalog/import", json={"rel_path": bad_rel}).status_code
                == 422
            )

        # Non-PDF, bad %PDF- header, empty PDF, missing file, >30MB -> fail closed!
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/notes.txt"}
            ).status_code
            == 422
        )
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/fake.pdf"}
            ).status_code
            == 422
        )
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/empty.pdf"}
            ).status_code
            == 422
        )
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/missing.pdf"}
            ).status_code
            == 404
        )
        with monkeypatch.context() as mp:
            mp.setattr(sources, "_MAX_BYTES", 32)
            assert (
                api.post(
                    f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/good.pdf"}
                ).status_code
                == 413
            )

        # local_primary / unauthenticated rejected with 403 on both GET and POST.
        api.app.state.report_principal_resolver = None
        assert api.get(f"{DRAFTS}/local-catalog").status_code == 403
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/招商证券/good.pdf"}
            ).status_code
            == 403
        )


def test_local_catalog_unmounted_and_workdisk_uuid_mismatch(tmp_path, monkeypatch):
    missing_root = tmp_path / "does_not_exist"
    api, store = _build_test_app(
        tmp_path,
        monkeypatch,
        catalog_roots=[("archive", missing_root)],
    )
    with api:
        data = _ok(api.get(f"{DRAFTS}/local-catalog"))
        assert data["available"] is False
        assert data["brokers"] == []
        assert data["items"] == []
        assert (
            api.post(
                f"{DRAFTS}/local-catalog/import", json={"rel_path": "archive/a/b.pdf"}
            ).status_code
            == 503
        )

    # WorkDisk APFS VolumeUUID mismatch fails closed cleanly.
    fake_mount = tmp_path / "FakeWorkDisk"
    fake_pdfs = fake_mount / "pdfs" / "广发证券"
    fake_pdfs.mkdir(parents=True)
    (fake_pdfs / "r.pdf").write_bytes(_make_pdf_bytes("hello"))

    wrong_plist = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<plist version="1.0"><dict><key>VolumeUUID</key>'
        b"<string>00000000-0000-0000-0000-000000000000</string></dict></plist>"
    )
    local_catalog.clear_workdisk_uuid_cache()
    with patch(
        "app.research_web.research_rsi.local_catalog.subprocess.run",
        return_value=SimpleNamespace(stdout=wrong_plist),
    ):
        res = local_catalog.list_catalog(
            store,
            "alice",
            roots=[("archive", fake_mount / "pdfs")],
            expected_workdisk_uuid=EXPECTED_WORKDISK_UUID,
            workdisk_mount=str(fake_mount),
        )
        assert res["available"] is False
        assert res["items"] == []
        with pytest.raises(StoreError) as exc:
            local_catalog.import_catalog_pdf(
                store,
                "alice",
                "archive/广发证券/r.pdf",
                roots=[("archive", fake_mount / "pdfs")],
                expected_workdisk_uuid=EXPECTED_WORKDISK_UUID,
                workdisk_mount=str(fake_mount),
            )
        assert exc.value.status == 503


# ======================================================================
# 2. M5 Auto-ETF Vehicles & Plan Builder + Dividend / Index / Restriction
# ======================================================================


def test_backtest_vehicles_discovery_listed_at_and_unavailable_pit(tmp_path, monkeypatch):
    db_path = _create_rich_pit_lake(tmp_path / "research.sqlite3")
    api, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=db_path)
    draft_id, _ = _seed_approved_real_draft(
        store, "alice", _make_pdf_bytes("test"), periods=[{"period": "2024-12", "target": 0.8}]
    )

    with api:
        resp = api.get(f"{DRAFTS}/{draft_id}/rsi/backtest/vehicles")
        assert "no-store" in resp.headers["cache-control"]
        body = _ok(resp)
        assert body["pit_available"] is True
        items = body["items"]
        assert [i["symbol"] for i in items] == ["510880.SH", "515080.SH", "512890.SH"]

        etf_515080 = next(i for i in items if i["symbol"] == "515080.SH")
        assert etf_515080["name"] == "中证红利ETF招商"
        assert (
            etf_515080["listed_at"] == "2024-10-08"
        )  # derived MIN(trade_date) since list_date is NULL
        assert etf_515080["bar_start"] == "2024-10-08"
        assert etf_515080["bar_end"] == "2025-01-27"
        assert etf_515080["bar_count"] == 11
        assert etf_515080["nav_count"] == 10
        assert etf_515080["lot"] == 100
        assert etf_515080["currency"] == "CNY"

        # Missing PIT lake -> pit_available: False cleanly.
        store.rsi_verify_account = build_default_account_verifier(
            store, lake_db_path=tmp_path / "missing.sqlite3"
        )
        unavail = _ok(api.get(f"{DRAFTS}/{draft_id}/rsi/backtest/vehicles"))
        assert unavail == {"pit_available": False, "items": []}

        # Nonexistent draft -> 404; local_primary -> 403.
        assert api.get(f"{DRAFTS}/no-such-draft/rsi/backtest/vehicles").status_code == 404
        api.app.state.report_principal_resolver = None
        assert api.get(f"{DRAFTS}/{draft_id}/rsi/backtest/vehicles").status_code == 403


def test_etf_backtest_plan_clean_dividends_index_return_and_real_m5_dispatch(tmp_path, monkeypatch):
    db_path = _create_rich_pit_lake(tmp_path / "research.sqlite3", include_index_bars=True)
    before_bytes = db_path.read_bytes()
    api, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=db_path)

    periods = [
        {"period": "2024-09", "target": 1.0},
        {"period": "2024-10", "target": 1.0},
        {"period": "2024-11", "target": 0.8},
        {"period": "2024-12", "target": 0.8},
    ]
    draft_id, dec_id = _seed_approved_real_draft(
        store, "alice", _make_pdf_bytes("GF PB timing"), periods=periods
    )

    with api:
        plan_resp = api.post(
            f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
            json={
                "decision_id": dec_id,
                "symbol": "515080.SH",
                "account_id": "acct-etf-515080",
                "initial_cash": 100000,
                "fee_bps": 1.0,
                "slippage_bps": 2.0,
                "fill_price_basis": "open",
                "include_dividends": True,
                "bind_pit_replay_receipt": True,
            },
        )
        assert "no-store" in plan_resp.headers["cache-control"]
        plan = _ok(plan_resp)

        assert plan["vehicle"]["symbol"] == "515080.SH"
        assert plan["vehicle"]["listed_at"] == "2024-10-08"
        assert plan["account"] == {"id": "acct-etf-515080", "cash": 100000.0}
        assert plan["events_sha256"] == rsi_digest(plan["events"])
        assert plan["receipt_bound"] is True
        assert len(plan["pit_evidence_refs"]) >= 4

        # Verify clean split-safe dividends (0.06 on 2024-11-15, 0.03 on 2024-12-16) were emitted.
        div_events = [e for e in plan["events"] if e["kind"] == "dividend"]
        assert [(e["date"], e["per_share"]) for e in div_events] == [
            ("2024-11-15", 0.06),
            ("2024-12-16", 0.03),
        ]

        # Verify mark.index_return populated from PIT index_daily_bars -> theory.nav & 6-factor diffs present!
        mark_events = [e for e in plan["events"] if e["kind"] == "mark"]
        assert mark_events and all("index_return" in m for m in mark_events)
        preview = plan["preview"]
        assert preview["theory"]["nav"] is not None
        assert preview["vehicle"]["nav"] is not None
        assert preview["account"]["nav"] > 100000.0
        assert preview["ledger"]["nav"] == preview["account"]["nav"]
        assert isinstance(preview["entries"], list) and len(preview["entries"]) == len(
            plan["events"]
        )
        assert preview["gaps"] == []
        assert set(preview["differences"]) == {
            "tracking",
            "exposure",
            "execution_and_cash",
            "slippage",
            "fees",
            "account_vs_theory",
        }
        assert len(preview["curve"]) >= 4

        # Dispatch real M5 `backtest` command using the exact planned vehicle/account/events!
        view = _ok(api.get(f"{DRAFTS}/{draft_id}/rsi"))
        bt_view = _ok(
            api.post(
                f"{DRAFTS}/{draft_id}/rsi",
                json={
                    "request_id": "m5-auto-bt-1",
                    "expected_revision": view["revision"],
                    "action": "backtest",
                    "payload": {
                        "decision_id": dec_id,
                        "vehicle": plan["vehicle"],
                        "account": plan["account"],
                        "events": plan["events"],
                    },
                },
            )
        )
        bt_rec = bt_view["records"][-1]["result"]
        assert bt_rec["status"] == "complete"
        assert bt_rec["account"]["nav"] == preview["account"]["nav"]
        assert any(r.startswith("pit-replay-bt:") for r in bt_rec["evidence_refs"])
        assert any(r.startswith("pit-bar:515080.SH") for r in bt_rec["evidence_refs"])

    # Strictly read-only PIT lake never mutated.
    assert db_path.read_bytes() == before_bytes


def test_etf_backtest_plan_split_safe_reverse_split_510880_and_missing_index_gap(
    tmp_path, monkeypatch
):
    # Reverse-split 510880.SH with 0 adjustment_factors AND no PIT index_daily_bars!
    db_path = _create_rich_pit_lake(
        tmp_path / "research.sqlite3",
        include_index_bars=False,
        include_adj_div_for_510880=False,
    )
    api, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=db_path)
    periods = [
        {"period": "2024-10", "target": 1.0},
        {"period": "2024-11", "target": 0.8},
        {"period": "2024-12", "target": 0.8},
    ]
    draft_id, dec_id = _seed_approved_real_draft(
        store, "alice", _make_pdf_bytes("GF PB timing"), periods=periods
    )

    with api:
        plan = _ok(
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "510880.SH",
                    "account_id": "acct-510880",
                    "initial_cash": 100000,
                    "include_dividends": True,
                    "bind_pit_replay_receipt": True,
                },
            )
        )
        # ZERO fabricated dividends on reverse-split 510880.SH!
        assert [e for e in plan["events"] if e["kind"] == "dividend"] == []
        # ZERO fabricated index_return when index_daily_bars has no data!
        marks = [e for e in plan["events"] if e["kind"] == "mark"]
        assert marks and all("index_return" not in m for m in marks)
        assert plan["preview"]["theory"]["nav"] is None

        gap_texts = " | ".join(g["blocked"] for g in plan["preview"]["gaps"])
        assert "拆分" in gap_texts or "adjustment_factors" in gap_texts
        assert "缺少指数全收益" in gap_texts

    # When adjustment_factors DOES contain authoritative div_cash_ps, it is used cleanly!
    db_adj = _create_rich_pit_lake(
        tmp_path / "research_adj.sqlite3",
        include_index_bars=False,
        include_adj_div_for_510880=True,
    )
    store.rsi_verify_account = build_default_account_verifier(store, lake_db_path=db_adj)
    with api:
        plan_adj = _ok(
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "510880.SH",
                    "account_id": "acct-510880-adj",
                    "initial_cash": 100000,
                    "include_dividends": True,
                    "bind_pit_replay_receipt": False,
                },
            )
        )
        adj_divs = [e for e in plan_adj["events"] if e["kind"] == "dividend"]
        assert [(e["date"], e["per_share"]) for e in adj_divs] == [("2025-01-15", 0.142)]


def test_etf_backtest_plan_unlisted_suspended_and_limit_locked_dates(tmp_path, monkeypatch):
    db_path = _create_rich_pit_lake(tmp_path / "research.sqlite3", include_index_bars=True)
    api, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=db_path)
    # 512890.SH:
    # - 2024-09 -> fill 2024-10-08: before listed_at (2024-11-01) -> unlisted!
    # - 2024-10 -> fill 2024-11-01: volume=0 -> suspended!
    # - 2024-11 -> fill 2024-12-02: pct_chg=10.0 -> limit_locked!
    # - 2024-12 -> fill 2025-01-02: normal tradable -> executed!
    periods = [
        {"period": "2024-09", "target": 1.0},
        {"period": "2024-10", "target": 1.0},
        {"period": "2024-11", "target": 0.8},
        {"period": "2024-12", "target": 0.8},
    ]
    draft_id, dec_id = _seed_approved_real_draft(
        store, "alice", _make_pdf_bytes("GF PB timing"), periods=periods
    )

    with api:
        plan = _ok(
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "512890.SH",
                    "account_id": "acct-512890",
                    "initial_cash": 100000,
                    "include_dividends": False,
                    "bind_pit_replay_receipt": True,
                },
            )
        )
        fills = {e["date"]: e for e in plan["events"] if e["kind"] == "fill"}
        assert fills["2024-10-08"]["eligible"] is False
        assert fills["2024-11-01"]["suspended"] is True
        assert fills["2024-12-02"]["limit_locked"] is True
        assert fills["2025-01-02"]["quantity"] > 0 and fills["2025-01-02"]["price"] == 1.21

        # Curve preserves exact restriction reasons without fabricating fills.
        curve_by_date = {c["date"]: c for c in plan["preview"]["curve"] if c["kind"] == "fill"}
        assert curve_by_date["2024-10-08"]["posted"] is False
        assert curve_by_date["2024-10-08"]["reason"] == "尚未上市"
        assert curve_by_date["2024-11-01"]["posted"] is False
        assert curve_by_date["2024-11-01"]["reason"] == "停牌或状态未知"
        assert curve_by_date["2024-12-02"]["posted"] is False
        assert curve_by_date["2024-12-02"]["reason"] == "涨跌停限制"
        assert curve_by_date["2025-01-02"]["posted"] is True
        assert isinstance(plan["preview"]["ledger"], dict)
        unfilled_reasons = {
            e["event"]["date"]: e["reason"]
            for e in plan["preview"]["entries"]
            if e["event"]["kind"] == "fill" and not e["posted"]
        }
        assert unfilled_reasons == {
            "2024-10-08": "尚未上市",
            "2024-11-01": "停牌或状态未知",
            "2024-12-02": "涨跌停限制",
        }

        # Bound pit_lake_replay receipt verifies cleanly through real M5 backtest!
        view = _ok(api.get(f"{DRAFTS}/{draft_id}/rsi"))
        bt_view = _ok(
            api.post(
                f"{DRAFTS}/{draft_id}/rsi",
                json={
                    "request_id": "m5-restricted-bt",
                    "expected_revision": view["revision"],
                    "action": "backtest",
                    "payload": {
                        "decision_id": dec_id,
                        "vehicle": plan["vehicle"],
                        "account": plan["account"],
                        "events": plan["events"],
                    },
                },
            )
        )
        bt_res = bt_view["records"][-1]["result"]
        assert bt_res["status"] == "complete"
        assert any(r.startswith("pit-restricted:512890.SH") for r in bt_res["evidence_refs"])
        assert any(r.startswith("pit-replay-bt:") for r in bt_res["evidence_refs"])


# ======================================================================
# 3. Account Verifier M5 vs M6 Strict Receipt Boundary
# ======================================================================


def test_pit_lake_replay_receipt_accepted_by_m5_strictly_rejected_by_m6(tmp_path):
    db_path = _create_rich_pit_lake(tmp_path / "research.sqlite3", include_index_bars=True)
    store = Store(tmp_path / "store")
    store.save()
    verifier = build_default_account_verifier(store, lake_db_path=db_path)
    store.rsi_verify_account = verifier

    periods = [{"period": "2024-12", "target": 0.8}]
    draft_id, dec_id = _seed_approved_real_draft(
        store, "alice", _make_pdf_bytes("test"), periods=periods
    )
    sources.bind_request(
        SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(research=SimpleNamespace(store=store)))
        )
    )

    plan = etf_backtest_builder.build_etf_backtest_plan(
        store,
        "alice",
        draft_id,
        decision_id=dec_id,
        symbol="515080.SH",
        account_id="acct-boundary",
        initial_cash=100000,
        include_dividends=False,
        bind_pit_replay_receipt=True,
        as_of_now="2025-01-28T08:00:00+00:00",
        verifier=verifier,
    )
    assert plan["receipt_bound"] is True

    base_records = store.data["research_rsi"]["alice"][draft_id]["records"]
    bt_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "now": "2025-01-28T08:00:00+00:00",
        "records": base_records,
        "verify_account": verifier,
    }
    bt_payload = {
        "decision_id": dec_id,
        "vehicle": plan["vehicle"],
        "account": plan["account"],
        "events": plan["events"],
    }

    # 1. M5 backtest ACCEPTS bound pit_lake_replay receipt.
    ok_bt = backtest.apply("backtest", bt_payload, bt_ctx)
    assert ok_bt["status"] == "complete"
    assert any(r.startswith("pit-replay-bt:") for r in ok_bt["evidence_refs"])

    # 2. Tampering with events (e.g. changing fee) invalidates events_sha256 -> M5 FAILS CLOSED!
    tampered_events = [({**e, "fee": 0.0} if e["kind"] == "fill" else e) for e in plan["events"]]
    assert (
        backtest.apply("backtest", {**bt_payload, "events": tampered_events}, bt_ctx)["status"]
        == "blocked"
    )

    # 3. Cross-account owner mismatch -> M5 FAILS CLOSED!
    assert verifier("backtest", bt_payload, {**bt_ctx, "owner": "bob", "actor": "bob"}) is None

    # 4. Even if someone crafts a `<account_id>.json` with source="pit_lake_replay" AND
    # matching M6 `events` and `statements`, M6 `event` and `reconcile` MUST STRICTLY REJECT IT!
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "acct-boundary",
        {
            "source": SOURCE_PIT_LAKE_REPLAY,
            "backtests": [
                {
                    "receipt_id": "replay-json-1",
                    "account_id": "acct-boundary",
                    "symbol": "515080.SH",
                    "opening_cash": 100000.0,
                    "events_sha256": plan["events_sha256"],
                }
            ],
            "events": [
                {
                    "receipt_id": "forged-sim-fill-1",
                    "event_id": "ev-fill-1",
                    "kind": "fill",
                    "symbol": "515080.SH",
                    "date": "2025-01-02",
                    "order_id": "o1",
                    "quantity": 100,
                    "price": 1.60,
                    "fee": 1.0,
                }
            ],
            "statements": [
                {
                    "receipt_id": "forged-sim-stmt-1",
                    "as_of_date": "2025-01-02",
                    "cash": 9839.0,
                    "positions": {"515080.SH": 100},
                    "fees": 1.0,
                    "settlement": 161.0,
                    "pending": ["o1"],
                }
            ],
        },
    )

    start_record = {
        "id": "st1",
        "action": "start",
        "mode": "real",
        "actor": "alice",
        "created_at": "2025-01-02T01:00:00+00:00",
        "result": {
            "status": "complete",
            "gaps": [],
            "state": "running",
            "account": "acct-boundary",
            "version": "run1",
            "backtest_id": "bt1",
            "duration": 1,
            "required_events": ["fill"],
            "limits": {"max_order_value": 1000},
            "expires_at": "2025-02-01T00:00:00+00:00",
            "started_at": "2025-01-02T01:00:00+00:00",
            "first_period": "2024-12",
            "vehicle": plan["vehicle"],
            "ledger": {
                "cash": 10000.0,
                "positions": {},
                "fees": 0.0,
                "settlement": 0.0,
                "dividends": 0.0,
                "fx": 1.0,
                "price": 0.0,
                "nav": 10000.0,
                "fx_pnl": 0.0,
            },
            "orders": {"o1": {"remaining": 100, "spent": 0}},
            "settlements": {},
            "pending": ["o1"],
            "order_check": {"side": "buy"},
            "reconciled": False,
            "observation_complete": False,
            "sample_complete": False,
        },
    }
    sim_ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "now": "2025-01-02T07:30:00+00:00",
        "records": [start_record],
        "verify_account": verifier,
    }
    fill_payload = {
        "start_id": "st1",
        "event_id": "ev-fill-1",
        "event": {
            "kind": "fill",
            "order_id": "o1",
            "quantity": 100,
            "price": 1.60,
            "fee": 1.0,
        },
    }
    rec_payload = {
        "start_id": "st1",
        "statement": {
            "cash": 9839.0,
            "positions": {"515080.SH": 100},
            "fees": 1.0,
            "settlement": 161.0,
            "pending": ["o1"],
        },
    }
    # M6 `event` and `reconcile` MUST reject pit_lake_replay receipts fail-closed!
    assert verifier("event", fill_payload, sim_ctx) is None
    assert verifier("reconcile", rec_payload, sim_ctx) is None
    assert simulation.apply("event", fill_payload, sim_ctx)["status"] == "blocked"
    assert simulation.apply("reconcile", rec_payload, sim_ctx)["status"] == "blocked"

    # 5. Once replaced with a genuine `broker_statement` receipt, M6 succeeds AND
    # re-binding pit_lake_replay does NOT overwrite the broker_statement file!
    write_account_receipt_json(
        verifier.receipt_root,
        "alice",
        "acct-boundary",
        {
            "source": "broker_statement",
            "events": [
                {
                    "receipt_id": "real-broker-fill-1",
                    "event_id": "ev-fill-1",
                    "kind": "fill",
                    "symbol": "515080.SH",
                    "date": "2025-01-02",
                    "order_id": "o1",
                    "quantity": 100,
                    "price": 1.60,
                    "fee": 1.0,
                }
            ],
        },
    )
    etf_backtest_builder.build_etf_backtest_plan(
        store,
        "alice",
        draft_id,
        decision_id=dec_id,
        symbol="515080.SH",
        account_id="acct-boundary",
        initial_cash=100000,
        include_dividends=False,
        bind_pit_replay_receipt=True,
        as_of_now="2025-01-28T08:00:00+00:00",
        verifier=verifier,
    )
    sim_ok = simulation.apply("event", fill_payload, sim_ctx)
    assert sim_ok["status"] == "complete"
    assert any(r.startswith("stmt-ev:real-broker-fill-1") for r in sim_ok["evidence_refs"])


def test_backtest_plan_validation_and_auth_fail_closed(tmp_path, monkeypatch):
    db_path = _create_rich_pit_lake(tmp_path / "research.sqlite3")
    api, store = _build_test_app(tmp_path, monkeypatch, lake_db_path=db_path)
    draft_id, dec_id = _seed_approved_real_draft(
        store, "alice", _make_pdf_bytes("test"), periods=[{"period": "2024-12", "target": 0.8}]
    )

    with api:
        # Unknown symbol -> 404.
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "599999.SH",
                    "account_id": "acct1",
                },
            ).status_code
            == 404
        )
        # Unapproved period in `periods` subset -> 422.
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "515080.SH",
                    "account_id": "acct1",
                    "periods": ["2020-01"],
                },
            ).status_code
            == 422
        )
        # Invalid decision_id -> 404; invalid fill_price_basis / bool cash -> 422.
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={"decision_id": "missing-dec", "symbol": "515080.SH", "account_id": "acct1"},
            ).status_code
            == 404
        )
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "515080.SH",
                    "account_id": "acct1",
                    "initial_cash": True,
                },
            ).status_code
            == 422
        )
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={
                    "decision_id": dec_id,
                    "symbol": "515080.SH",
                    "account_id": "acct1",
                    "fill_price_basis": "vwap",
                },
            ).status_code
            == 422
        )
        # Missing PIT lake -> 503.
        store.rsi_verify_account = build_default_account_verifier(
            store, lake_db_path=tmp_path / "absent.sqlite3"
        )
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={"decision_id": dec_id, "symbol": "515080.SH", "account_id": "acct1"},
            ).status_code
            == 503
        )
        # local_primary / unauthenticated -> 403.
        api.app.state.report_principal_resolver = None
        assert (
            api.post(
                f"{DRAFTS}/{draft_id}/rsi/backtest/plan",
                json={"decision_id": dec_id, "symbol": "515080.SH", "account_id": "acct1"},
            ).status_code
            == 403
        )


# ======================================================================
# 4. Optional Read-Only Live WorkDisk Smoke (CI-Safe Skip If Unmounted)
# ======================================================================


def test_live_workdisk_readonly_catalog_and_etf_smoke_if_mounted(tmp_path):
    """Read-only smoke against real WorkDisk archive + PIT lake when mounted."""
    wd_root = Path("/Volumes/WorkDisk/Data/RWB")
    lake_db = wd_root / "a_share_research_lake/lake/research.sqlite3"
    if not (wd_root / "crawlers-zq-archive-20261127/pdfs").is_dir() or not lake_db.is_file():
        pytest.skip("WorkDisk not mounted in this environment")

    store = Store(tmp_path / "store")
    store.save()
    verifier = WorkDiskAccountVerifier(store.root, lake_db_path=lake_db)
    conn = verifier._open_lake_ro()
    if conn is None:
        pytest.skip("WorkDisk APFS UUID unavailable")
    conn.close()

    # 1. Read-only local catalog scan & import of a real broker PDF into tmp_path store.
    cat = local_catalog.list_catalog(store, "alice", broker="国泰海通", q="红利", limit=10)
    assert cat["available"] is True
    assert cat["items"], "Expected real 国泰海通 dividend PDF on WorkDisk"
    sample_rel = cat["items"][0]["rel_path"]
    imp = local_catalog.import_catalog_pdf(store, "alice", sample_rel)
    assert imp["upload"]["owner"] == "alice"
    assert imp["upload"]["size_bytes"] > 0

    # 2. Read-only PIT vehicle discovery: 510880.SH / 515080.SH / 512890.SH / 513530.SH.
    vehicles = etf_backtest_builder.list_backtest_vehicles(store, limit=20, verifier=verifier)
    assert vehicles["pit_available"] is True
    found_syms = {v["symbol"] for v in vehicles["items"]}
    assert {"510880.SH", "515080.SH", "512890.SH", "513530.SH"} <= found_syms
    v515080 = next(v for v in vehicles["items"] if v["symbol"] == "515080.SH")
    assert v515080["listed_at"] == v515080["bar_start"] and v515080["bar_count"] > 1000

    # 3. Split-safe dividend check on live 515080.SH (clean) vs 510880.SH (reverse-split gap).
    conn = verifier._open_lake_ro()
    assert conn is not None
    try:
        from datetime import date

        today = date(2026, 12, 30)
        nav_515080 = etf_backtest_builder._load_symbol_navs(conn, "515080.SH", today)
        divs_515080, mode_515080, gaps_515080 = etf_backtest_builder.detect_split_safe_dividends(
            conn,
            "515080.SH",
            nav_515080,
            start_date="2020-01-01",
            end_date="2026-12-30",
            as_of_date=today,
        )
        assert mode_515080 == "nav_diff_clean"
        assert len(divs_515080) >= 15 and not gaps_515080

        nav_510880 = etf_backtest_builder._load_symbol_navs(conn, "510880.SH", today)
        divs_510880, mode_510880, gaps_510880 = etf_backtest_builder.detect_split_safe_dividends(
            conn,
            "510880.SH",
            nav_510880,
            start_date="2020-01-01",
            end_date="2026-12-30",
            as_of_date=today,
        )
        assert mode_510880 == "split_ambiguous"
        assert divs_510880 == {} and len(gaps_510880) == 1
    finally:
        conn.close()
