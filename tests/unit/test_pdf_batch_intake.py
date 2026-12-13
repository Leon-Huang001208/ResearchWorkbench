"""Unit tests for L0 zero-Token PDF batch intake, deduplication, and audit stats."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Self

import pytest

from app.research_web.research_skills.mineru_pdf_intake import (
    PdfExtractionResult,
    compute_file_sha256,
)
from research_engine.knowledge import pdf_batch_intake
from research_engine.knowledge.pdf_batch_intake import run_pdf_batch_intake


def _write_minimal_pdf(path: Path, text: str) -> None:
    """Create a valid minimal single-page PDF containing ASCII text without external writers."""
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 750 Td ({safe}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
        + stream
        + b"\nendstream endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(buf))


def test_pdf_batch_intake_deduplication_and_audit_portable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Portable unit test (no pypdfium2 required) verifying SHA-256 dedup, triage, and no raw copy."""
    archive = tmp_path / "archive"
    pdfs_dir = archive / "pdfs"
    vault = tmp_path / "research-wiki"

    pdf_a = pdfs_dir / "国金证券" / "国金证券_电子行业深度报告_HBM周期_20261201.pdf"
    pdf_a_dup = pdfs_dir / "国金证券" / "国金证券_电子行业深度报告_HBM周期_副本.pdf"
    pdf_bad = pdfs_dir / "天风证券" / "天风证券_损坏文件.pdf"
    pdf_a.parent.mkdir(parents=True, exist_ok=True)
    pdf_bad.parent.mkdir(parents=True, exist_ok=True)
    pdf_a.write_bytes(b"%PDF-1.4 sample payload")
    pdf_a_dup.write_bytes(pdf_a.read_bytes())
    pdf_bad.write_bytes(b"CORRUPT")

    def fake_extract(pdf_path: Path, derived_dir: Path, **kwargs: object) -> PdfExtractionResult:
        sha = str(kwargs.get("source_sha256") or compute_file_sha256(pdf_path))
        if "损坏" in pdf_path.name:
            return PdfExtractionResult(
                source_path=str(pdf_path),
                source_sha256=sha,
                doc_id=f"src_{sha[:16]}",
                atom_id=f"atom_{sha[:16]}",
                title=pdf_path.stem,
                broker=str(kwargs.get("broker", "")),
                publish_date="",
                page_count=0,
                char_count=0,
                chars_per_page=0.0,
                is_scanned=False,
                engine_used="fake",
                status="failed",
                error="corrupt_pdf",
            )
        derived_dir.mkdir(parents=True, exist_ok=True)
        md_path = derived_dir / "content.md"
        md_path.write_text("# HBM 周期深度\n\n## Page 1\nHBM3E 产能紧张。", encoding="utf-8")
        return PdfExtractionResult(
            source_path=str(pdf_path),
            source_sha256=sha,
            doc_id=f"src_{sha[:16]}",
            atom_id=f"atom_{sha[:16]}",
            title=pdf_path.stem,
            broker=str(kwargs.get("broker", "")),
            publish_date="2026-12-01",
            page_count=22,
            char_count=24000,
            chars_per_page=1090.9,
            is_scanned=False,
            engine_used="fake",
            status="ok",
            markdown_path=str(md_path),
            value_tier="P0_deep_framework",
            report_type="deep_framework",
            sw1="电子",
        )

    monkeypatch.setattr(pdf_batch_intake, "extract_pdf_local", fake_extract)

    summary = run_pdf_batch_intake(
        source_dir=archive,
        vault_root=vault,
        workers=1,
        rebuild_index=True,
    )
    assert summary["total_pdfs_scanned"] == 3
    assert summary["unique_sha256_count"] == 2
    assert summary["exact_duplicate_count"] == 1
    assert summary["succeeded_ok"] == 1
    assert summary["failed_count"] == 1
    assert list(vault.rglob("*.pdf")) == []

    # Resuming a second run MUST reuse the completed PDF without re-extracting it
    summary_resumed = run_pdf_batch_intake(
        source_dir=archive,
        vault_root=vault,
        workers=1,
        rebuild_index=False,
        resume_existing=True,
    )
    assert summary_resumed["resumed_reused_count"] == 1
    assert summary_resumed["succeeded_ok"] == 1
    manifest = json.loads(
        (vault / "00-intake" / "pdf-intake-manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["summary"]["value_tier_counts"]["P0_deep_framework"] == 1
    assert (vault / "00-intake" / "value-triage-queue.json").is_file()
    assert (vault / "00-intake" / "pdf-audit-summary.md").is_file()
    assert (vault / "wiki_index.sqlite").is_file()


def test_pdf_batch_intake_real_pypdfium2_end_to_end(tmp_path: Path) -> None:
    """Real PDF extraction test executed when pypdfium2 is installed (offline lake venv)."""
    pytest.importorskip("pypdfium2")
    archive = tmp_path / "archive_real"
    pdfs_dir = archive / "pdfs"
    vault = tmp_path / "research-wiki-real"

    body_text = " ".join(
        ["AI semiconductor HBM3E optical module 800G cloud CapEx cycle report 600519.SH"] * 8
    )
    pdf_a = pdfs_dir / "国金证券" / "国金证券_电子行业深度报告_HBM周期_20261201.pdf"
    pdf_a_dup = pdfs_dir / "国金证券" / "国金证券_电子行业深度报告_HBM周期_副本.pdf"
    pdf_corrupt = pdfs_dir / "天风证券" / "天风证券_损坏文件.pdf"

    _write_minimal_pdf(pdf_a, body_text)
    pdf_a_dup.write_bytes(pdf_a.read_bytes())
    pdf_corrupt.parent.mkdir(parents=True, exist_ok=True)
    pdf_corrupt.write_bytes(b"NOT_A_VALID_PDF_FILE_CONTENT")

    summary = run_pdf_batch_intake(
        source_dir=archive,
        vault_root=vault,
        workers=1,
        rebuild_index=True,
    )
    assert summary["total_pdfs_scanned"] == 3
    assert summary["unique_sha256_count"] == 2
    assert summary["exact_duplicate_count"] == 1
    assert summary["succeeded_ok"] == 1
    assert summary["failed_count"] == 1
    assert list(vault.rglob("*.pdf")) == []

    # Resuming a second run MUST reuse the completed PDF without re-extracting it
    summary_resumed = run_pdf_batch_intake(
        source_dir=archive,
        vault_root=vault,
        workers=1,
        rebuild_index=False,
        resume_existing=True,
    )
    assert summary_resumed["resumed_reused_count"] == 1
    assert summary_resumed["succeeded_ok"] == 1


def test_high_vector_density_skips_extract_tables_and_preserves_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify high-vector-density pages (> max_vector_objects) skip extract_tables() without hanging."""
    pytest.importorskip("pypdfium2")
    import sys
    import types

    from app.research_web.research_skills.mineru_pdf_intake import extract_pdf_local

    pdf_file = tmp_path / "dense_vector_chart.pdf"
    body_text = " ".join(["Dense vector chart research report 300308.SZ optical module 800G"] * 8)
    _write_minimal_pdf(pdf_file, body_text)

    extract_tables_called = False

    class _FakeDensePage:
        def __init__(self) -> None:
            self.width = 612.0
            self.height = 792.0
            self.rects = [{} for _ in range(1500)]
            self.lines = [{} for _ in range(1200)]
            self.curves = [{} for _ in range(200)]
            self.images: list[dict[str, float]] = []

        def extract_tables(self) -> list[object]:
            nonlocal extract_tables_called
            extract_tables_called = True
            raise AssertionError("extract_tables must be skipped on high-vector-density pages")

    class _FakePdf:
        def __init__(self) -> None:
            self.pages = [_FakeDensePage()]

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    fake_pdfplumber = types.ModuleType("pdfplumber")
    fake_pdfplumber.open = lambda _path: _FakePdf()  # type: ignore[attr-defined]
    fake_utils = types.ModuleType("pdfplumber.utils")
    fake_exceptions = types.ModuleType("pdfplumber.utils.exceptions")

    class _FakePdfminerException(Exception):
        pass

    fake_exceptions.PdfminerException = _FakePdfminerException  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pdfplumber", fake_pdfplumber)
    monkeypatch.setitem(sys.modules, "pdfplumber.utils", fake_utils)
    monkeypatch.setitem(sys.modules, "pdfplumber.utils.exceptions", fake_exceptions)

    derived = tmp_path / "derived_dense"
    res = extract_pdf_local(
        pdf_file,
        derived,
        max_vector_objects=2500,
        engine="auto_l0",
    )
    assert res.status == "ok"
    assert extract_tables_called is False
    assert any("high_vector_density_table_skipped:2900" in w for w in res.extra_warnings)
    assert res.char_count > 100
    assert Path(res.markdown_path).is_file()
