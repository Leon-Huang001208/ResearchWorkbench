"""M2-A real-mode upload/preview isolation, operator grants CLI, and real-PDF evidence tests."""

import hashlib
import json
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.research_rsi import evidence, grants, sources
from app.research_web.store import Store, StoreError
from scripts import rsi_grants
from scripts.dev_preview import DevPreviewMiddleware

DRAFTS = "/api/research/research-drafts"


def _make_pdf_bytes(*pages_text: str) -> bytes:
    """Create a real multi-page PDF in memory using reportlab."""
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


@pytest.fixture
def m2a_api(tmp_path, monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    store = Store(tmp_path / "store")
    store.save()
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}

    @app.exception_handler(StoreError)
    async def handle_store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    with TestClient(app) as client:
        yield client


def _ok(response, expected=200):
    assert response.status_code == expected, response.text[:500]
    return response.json()


def test_upload_pdf_and_preview_account_isolation_and_a10_reviewer(m2a_api):
    api = m2a_api
    raw = _make_pdf_bytes("Page one dividend valuation note", "Page two closing summary")
    sha = hashlib.sha256(raw).hexdigest()

    uploaded = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("valuation-report.pdf", raw, "application/pdf")},
        ),
        201,
    )
    source = uploaded["source"]
    receipt = uploaded["upload"]
    assert source["source_id"] == f"upload:{sha}"
    assert source["version"] == sha
    assert source["href"] == f"{DRAFTS}/sources/upload/{sha}/preview"
    assert source["sample"] is False
    assert receipt["owner"] == "alice"
    assert receipt["sha256"] == sha
    assert receipt["filename"] == "valuation-report.pdf"
    assert receipt["size_bytes"] == len(raw)
    assert receipt["uploaded_at"]

    reloaded = Store(api.app.state.research.store.root)
    stored_receipt = reloaded.data["research_rsi_uploads"]["alice"][sha]
    assert set(stored_receipt) == {
        "owner",
        "sha256",
        "filename",
        "path",
        "size_bytes",
        "uploaded_at",
    }
    assert (reloaded.root / stored_receipt["path"]).is_file()

    # Alice sees her upload in /sources and can preview it safely.
    alice_sources = _ok(api.get(f"{DRAFTS}/sources"))["items"]
    assert any(item["source_id"] == f"upload:{sha}" for item in alice_sources)
    preview = api.get(source["href"])
    assert preview.status_code == 200
    assert preview.content == raw
    assert preview.headers["content-type"] == "application/pdf"
    assert "no-store" in preview.headers["cache-control"]
    assert "sandbox" in preview.headers["content-security-policy"]
    assert preview.headers["x-content-type-options"] == "nosniff"

    # Create Alice's draft on the real upload.
    draft = _ok(
        api.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "核对真实研报原文",
                "as_of": "2026-12-30",
                "request_id": "alice-real-1",
            },
        ),
        201,
    )
    assert (
        "Page one dividend valuation note"
        in _ok(api.get(f"{DRAFTS}/{draft['id']}/rsi/pages/1"))["text"]
    )

    # Bob cannot see, preview, or open Alice's upload.
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
    bob_sources = _ok(api.get(f"{DRAFTS}/sources"))["items"]
    assert not any(item["source_id"] == f"upload:{sha}" for item in bob_sources)
    denied_preview = api.get(source["href"])
    assert denied_preview.status_code == 403
    assert denied_preview.json()["error"]["code"] == "source_revoked"
    assert (
        api.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "越权引用",
                "as_of": "2026-12-30",
                "request_id": "bob-denied",
            },
        ).status_code
        == 403
    )

    # A10: Alice cannot assign Bob as reviewer before Bob independently uploads the same PDF.
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}
    denied_assign = api.post(
        f"{DRAFTS}/{draft['id']}/rsi",
        json={
            "action": "assign_review",
            "expected_revision": 0,
            "request_id": "assign-before-upload",
            "payload": {"reviewer_id": "bob", "expires_at": "2099-12-31T00:00:00+00:00"},
        },
    )
    assert denied_assign.status_code == 403

    # Bob independently uploads the identical PDF -> gets his own isolated copy and receipt.
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
    bob_upload = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("bob-copy.pdf", raw, "application/pdf")},
        ),
        201,
    )
    assert bob_upload["upload"]["owner"] == "bob"
    assert api.get(source["href"]).status_code == 200

    reloaded = Store(api.app.state.research.store.root)
    assert (
        reloaded.data["research_rsi_uploads"]["alice"][sha]["path"]
        != reloaded.data["research_rsi_uploads"]["bob"][sha]["path"]
    )

    # Now Alice's A10 reviewer assignment succeeds.
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}
    assigned = _ok(
        api.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "assign_review",
                "expected_revision": 0,
                "request_id": "assign-after-upload",
                "payload": {"reviewer_id": "bob", "expires_at": "2099-12-31T00:00:00+00:00"},
            },
        )
    )
    assert assigned["records"][-1]["result"]["reviewer_id"] == "bob"


def test_upload_validation_local_primary_and_missing_file_fail_closed(m2a_api, monkeypatch):
    api = m2a_api
    raw = _make_pdf_bytes("Valid PDF body")

    # Invalid extension, bad header, empty file, oversized file.
    assert (
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("notes.txt", raw, "text/plain")},
        ).status_code
        == 422
    )
    assert (
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("fake.pdf", b"NOT-A-PDF", "application/pdf")},
        ).status_code
        == 422
    )
    assert (
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("empty.pdf", b"", "application/pdf")},
        ).status_code
        == 422
    )
    with monkeypatch.context() as patch:
        patch.setattr(sources, "_MAX_BYTES", 64)
        oversized = api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("big.pdf", raw, "application/pdf")},
        )
        assert oversized.status_code == 413

    # Upload once cleanly, then test missing/tampered file on disk.
    uploaded = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("real.pdf", raw, "application/pdf")},
        ),
        201,
    )
    sha = uploaded["upload"]["sha256"]
    store = api.app.state.research.store
    stored_path = store.root / store.data["research_rsi_uploads"]["alice"][sha]["path"]

    # Tampered bytes fail closed with 403.
    stored_path.write_bytes(b"%PDF-1.4 tampered")
    assert api.get(f"{DRAFTS}/sources/upload/{sha}/preview").status_code == 403

    # Missing file on disk fails closed with 404.
    stored_path.unlink()
    missing_resp = api.get(f"{DRAFTS}/sources/upload/{sha}/preview")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "source_missing"

    # local_primary (local_resident) is rejected on both upload and preview.
    api.app.state.report_principal_resolver = None
    assert (
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("local.pdf", raw, "application/pdf")},
        ).status_code
        == 403
    )
    assert api.get(f"{DRAFTS}/sources/upload/{sha}/preview").status_code == 403

    # Restore authenticated principal for long filename and rollback checks.
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}

    # Long broker PDF filename (>160 chars) truncates stem cleanly and preserves .pdf suffix.
    long_name = "招商证券_金融工程_" + ("行业轮动与估值周期深度研究报告" * 14) + ".pdf"
    assert len(long_name) > 160
    long_uploaded = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": (long_name, raw, "application/pdf")},
        ),
        201,
    )
    assert long_uploaded["upload"]["filename"].endswith(".pdf")
    assert len(long_uploaded["upload"]["filename"]) <= 160
    assert len(long_uploaded["upload"]["filename"].encode("utf-8")) <= 160
    assert api.get(long_uploaded["source"]["href"]).status_code == 200

    # Atomic rollback if store.save fails during upload.
    raw2 = _make_pdf_bytes("Rollback test PDF")
    sha2 = hashlib.sha256(raw2).hexdigest()
    with monkeypatch.context() as patch:
        patch.setattr(store, "save", Mock(side_effect=OSError("disk full")))
        failed = api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("rollback.pdf", raw2, "application/pdf")},
        )
        assert failed.status_code == 503
    assert sha2 not in store.data.get("research_rsi_uploads", {}).get("alice", {})


def test_legacy_session_upload_backward_compat_preview(m2a_api):
    api = m2a_api
    store = api.app.state.research.store
    sid = store.create("claw", "legacy-report")["id"]
    relative = "inputs/0123456789ab-legacy.pdf"
    pdf_bytes = _make_pdf_bytes("Legacy session upload content")
    path = store.directory(sid) / relative
    path.write_bytes(pdf_bytes)
    sha = hashlib.sha256(pdf_bytes).hexdigest()
    fid = hashlib.sha256(relative.encode()).hexdigest()[:24]
    store.session(sid)["upload_receipts"] = {
        fid: {"session_id": sid, "principal": "alice", "path": relative, "sha256": sha}
    }
    store.files(sid)
    store.save()

    listed = _ok(api.get(f"{DRAFTS}/sources"))["items"]
    legacy_card = next(item for item in listed if item["version"] == sha)
    assert legacy_card["href"] == f"{DRAFTS}/sources/upload/{sha}/preview"
    assert api.get(legacy_card["href"]).content == pdf_bytes

    api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
    assert api.get(legacy_card["href"]).status_code == 403

    api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}
    store.soft_delete(sid)
    assert api.get(legacy_card["href"]).status_code == 403


def test_dev_preview_18088_multi_account_upload_and_preview_isolation(m2a_api, tmp_path):
    m2a_api.app.state.report_principal_resolver = None
    preview = DevPreviewMiddleware(m2a_api.app, web_port=18088, dev_home=tmp_path / "dev")
    origin = "http://127.0.0.1:18088"
    admin_pdf = _make_pdf_bytes("Admin private report")
    user_pdf = _make_pdf_bytes("User private report")
    admin_sha = hashlib.sha256(admin_pdf).hexdigest()
    user_sha = hashlib.sha256(user_pdf).hexdigest()

    with TestClient(preview, base_url=origin, headers={"Origin": origin}) as client:
        # Missing X-RWB-Page-User rejected fail-closed.
        client.cookies.set("rwb_dev_user", "dev-admin")
        assert (
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("admin.pdf", admin_pdf, "application/pdf")},
            ).status_code
            == 401
        )

        # dev-admin uploads and previews its own PDF.
        client.headers["X-RWB-Page-User"] = "dev-admin"
        admin_res = _ok(
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("admin.pdf", admin_pdf, "application/pdf")},
            ),
            201,
        )
        assert admin_res["upload"]["owner"] == "dev-admin"
        assert (
            client.get(f"{DRAFTS}/sources/upload/{admin_sha}/preview?rwb_user=dev-admin").content
            == admin_pdf
        )

        # Switch to dev-user: stale tab query param rejected 401; direct preview rejected 403.
        client.cookies.set("rwb_dev_user", "dev-user")
        assert (
            client.get(
                f"{DRAFTS}/sources/upload/{admin_sha}/preview?rwb_user=dev-admin"
            ).status_code
            == 401
        )
        client.headers["X-RWB-Page-User"] = "dev-user"
        assert client.get(f"{DRAFTS}/sources/upload/{admin_sha}/preview").status_code == 403
        user_sources = _ok(client.get(f"{DRAFTS}/sources"))["items"]
        assert not any(item["version"] == admin_sha for item in user_sources)

        # dev-user uploads and previews its own PDF cleanly.
        user_res = _ok(
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("user.pdf", user_pdf, "application/pdf")},
            ),
            201,
        )
        assert user_res["upload"]["owner"] == "dev-user"
        assert client.get(f"{DRAFTS}/sources/upload/{user_sha}/preview").content == user_pdf

        # Logged-out cookie fails closed on both upload and preview.
        client.cookies.set("rwb_dev_logged_out", "1")
        assert client.get(f"{DRAFTS}/sources/upload/{user_sha}/preview").status_code == 401
        assert (
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("blocked.pdf", user_pdf, "application/pdf")},
            ).status_code
            == 401
        )


def test_large_pdf_bounded_page_range_and_chunk_pages(m2a_api, monkeypatch):
    api = m2a_api
    # Create a 4-page PDF and verify chunk_pages + bounded page_range without bypassing gaps.
    pages = [{"page": n, "text": f"Page {n} " + ("x" * 35_000)} for n in range(1, 5)]
    chunks = sources.chunk_pages(pages, max_chars=90_000)
    assert chunks == [(1, 2), (3, 4)]

    # Single page over limit still fails closed.
    with pytest.raises(StoreError) as exc_info:
        sources.chunk_pages([{"page": 1, "text": "x" * 100_001}], max_chars=100_000)
    assert exc_info.value.code == "document_too_large"

    doc = {
        "source_id": "upload:" + "a" * 64,
        "version": "a" * 64,
        "pages": pages,
        "page_count": 4,
    }
    captured_docs = []

    def fake_extractor(scoped_doc):
        captured_docs.append(scoped_doc)
        return [
            {
                "kind": "text",
                "page": 1,
                "locator": "第1页",
                "quote": "Page 1 xxx",
                "rule": "第一页要点",
                "key": True,
            }
        ]

    context = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": {"source_id": doc["source_id"], "version": doc["version"]}},
        "records": [],
        "now": "2026-12-30T00:00:00+00:00",
        "read_source": lambda _: doc,
        "extract": fake_extractor,
    }
    result = evidence.apply("extract", {"page_range": [1, 2]}, context)
    assert result["page_range"] == [1, 2]
    assert [p["page"] for p in captured_docs[0]["pages"]] == [1, 2]
    # Fail-closed coverage check still tracks uncovered pages [2, 3, 4].
    assert result["coverage"]["missing"] == [2, 3, 4]
    assert result["status"] == "partial" and result["gaps"]

    # Out-of-bounds page_range fails closed.
    for bad_payload in (
        {"page_range": [0, 2]},
        {"page_range": [3, 2]},
        {"page_range": [1, 5]},
    ):
        with pytest.raises(StoreError) as bad_exc:
            evidence.apply("extract", bad_payload, context)
        assert bad_exc.value.code == "invalid_pages"

    # Real multi-page PDF read_source(page_range=(2, 3)).
    raw = _make_pdf_bytes("P1 text", "P2 text", "P3 text")
    uploaded = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("multi.pdf", raw, "application/pdf")},
        ),
        201,
    )
    sha = uploaded["upload"]["sha256"]
    req = SimpleNamespace(app=api.app, state=SimpleNamespace())
    sources.bind_request(req)
    scoped = sources.read_source(
        api.app.state.research.store,
        "alice",
        {"source": {"source_id": f"upload:{sha}", "version": sha}},
        page_range=(2, 3),
    )
    assert scoped["page_count"] == 3
    assert scoped["page_range"] == [2, 3]
    assert [p["page"] for p in scoped["pages"]] == [2, 3]
    assert "P2 text" in scoped["pages"][0]["text"]


def _run_grants_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout_buf, stderr_buf = StringIO(), StringIO()
    with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
        rc = rsi_grants.main(argv)
    return rc, stdout_buf.getvalue(), stderr_buf.getvalue()


def test_operator_grants_cli_lifecycle_and_validation(tmp_path):
    root = tmp_path / "store"
    store = Store(root)
    store.save()
    version = "b" * 64
    recipient = "https://api.minimaxi.com/v1/chat/completions"

    # Paid grant via CLI.
    rc, stdout_text, _ = _run_grants_cli(
        [
            "grant",
            "--store-root",
            str(root),
            "--owner",
            "dev-admin",
            "--version",
            version,
            "--recipient",
            recipient,
            "--model",
            "MiniMax-M3.1-Flash",
            "--preference-version",
            "pref-v1",
            "--expires-at",
            "2099-12-31T00:00:00+00:00",
            "--limit",
            "500",
            "--upper-bound",
            "100",
            "--fixed-charge",
            "25",
            "--failure-charge",
            "5",
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(stdout_text)
    assert out["ok"] is True and out["grant"]["allowed"] is True
    assert out["grant"]["free"] is False
    assert out["grant"]["fixed_charge"] == 25

    # List active grants.
    rc, stdout_text, _ = _run_grants_cli(["list", "--store-root", str(root), "--json"])
    assert rc == 0
    listed = json.loads(stdout_text)
    assert len(listed["items"]) == 1 and listed["items"][0]["active"] is True

    # Revoke via CLI.
    rc, stdout_text, _ = _run_grants_cli(
        [
            "revoke",
            "--store-root",
            str(root),
            "--owner",
            "dev-admin",
            "--version",
            version,
            "--reason",
            "completed",
            "--json",
        ]
    )
    assert rc == 0
    revoked = json.loads(stdout_text)
    assert revoked["ok"] is True and revoked["grant"]["allowed"] is False

    # Default list excludes revoked; --include-revoked shows it.
    rc, stdout_text, _ = _run_grants_cli(["list", "--store-root", str(root), "--json"])
    assert rc == 0 and json.loads(stdout_text)["items"] == []
    rc, stdout_text, _ = _run_grants_cli(
        ["list", "--store-root", str(root), "--include-revoked", "--json"]
    )
    assert rc == 0 and len(json.loads(stdout_text)["items"]) == 1

    # Strict validation negative cases.
    bad_invocations = [
        # local_primary rejected
        [
            "grant",
            "--store-root",
            str(root),
            "--owner",
            "local_primary",
            "--version",
            version,
            "--recipient",
            recipient,
            "--model",
            "m",
            "--preference-version",
            "1",
            "--expires-at",
            "2099-12-31T00:00:00+00:00",
            "--free",
        ],
        # naive timestamp rejected
        [
            "grant",
            "--store-root",
            str(root),
            "--owner",
            "alice",
            "--version",
            version,
            "--recipient",
            recipient,
            "--model",
            "m",
            "--preference-version",
            "1",
            "--expires-at",
            "2099-12-31T00:00:00",
            "--free",
        ],
        # free + paid fields mutually exclusive
        [
            "grant",
            "--store-root",
            str(root),
            "--owner",
            "alice",
            "--version",
            version,
            "--recipient",
            recipient,
            "--model",
            "m",
            "--preference-version",
            "1",
            "--expires-at",
            "2099-12-31T00:00:00+00:00",
            "--free",
            "--limit",
            "100",
        ],
        # fixed_charge > upper_bound rejected
        [
            "grant",
            "--store-root",
            str(root),
            "--owner",
            "alice",
            "--version",
            version,
            "--recipient",
            recipient,
            "--model",
            "m",
            "--preference-version",
            "1",
            "--expires-at",
            "2099-12-31T00:00:00+00:00",
            "--limit",
            "100",
            "--upper-bound",
            "20",
            "--fixed-charge",
            "30",
            "--failure-charge",
            "5",
        ],
        # --require-upload when upload missing
        [
            "grant",
            "--store-root",
            str(root),
            "--owner",
            "alice",
            "--version",
            version,
            "--recipient",
            recipient,
            "--model",
            "m",
            "--preference-version",
            "1",
            "--expires-at",
            "2099-12-31T00:00:00+00:00",
            "--free",
            "--require-upload",
        ],
    ]
    for argv in bad_invocations:
        rc, _, stderr_text = _run_grants_cli([*argv, "--json"])
        assert rc == 1
        err = json.loads(stderr_text)
        assert err["ok"] is False and err["error"]["code"]


def test_operator_grant_enables_real_ai_extract_and_revoke_isolates(m2a_api, monkeypatch):
    from app.research_web.discovery import news_center

    api = m2a_api
    raw = _make_pdf_bytes("Synthetic real report quote for AI extract")
    uploaded = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("ai-extract.pdf", raw, "application/pdf")},
        ),
        201,
    )
    sha = uploaded["upload"]["sha256"]
    draft = _ok(
        api.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "验证服务端授权提取",
                "as_of": "2026-12-30",
                "request_id": "ai-draft",
            },
        ),
        201,
    )
    url = f"{DRAFTS}/{draft['id']}/rsi"

    # Without grant -> blocked, zero model calls.
    async def fake_resolve(_research):
        return ("https://mock.local/v1/chat/completions", "mock-model", "k")

    async def fake_chat(*_args, **_kwargs):
        return {
            "items": [
                {
                    "kind": "text",
                    "page": 1,
                    "locator": "第1段",
                    "quote": "Synthetic real report quote for AI extract",
                    "rule": "原文摘录",
                    "key": True,
                }
            ]
        }

    monkeypatch.setattr(news_center, "_resolve_lightweight_model", fake_resolve)
    monkeypatch.setattr(news_center, "_call_chat_json", fake_chat)

    blocked = _ok(
        api.post(
            url,
            json={
                "action": "extract",
                "expected_revision": 0,
                "request_id": "extract-no-grant",
                "payload": {},
            },
        )
    )
    assert blocked["records"][-1]["result"]["status"] == "blocked"

    # Grant via server-side operator module -> AI extract succeeds.
    grants.grant_extraction(
        api.app.state.research.store,
        owner="alice",
        version=sha,
        recipient="https://mock.local/v1/chat/completions",
        model="mock-model",
        preference_version="pref-1",
        expires_at="2099-12-31T00:00:00+00:00",
        free=True,
        require_upload=True,
    )
    extracted = _ok(
        api.post(
            url,
            json={
                "action": "extract",
                "expected_revision": 1,
                "request_id": "extract-with-grant",
                "payload": {},
            },
        )
    )
    assert len(extracted["records"][-1]["result"]["items"]) == 1
    assert extracted["records"][-1]["result"]["items"][0]["offset"] >= 0

    # Revoking the grant isolates the previously AI-extracted record.
    grants.revoke_extraction(api.app.state.research.store, owner="alice", version=sha)
    after_revoke = _ok(api.get(url))
    assert after_revoke["isolated_count"] == 1

    # Out-of-process CLI grant/revoke on dedicated sidecar is immediately visible to an
    # already-instantiated live Store and survives live_store.save() on index.json.
    live_store = api.app.state.research.store
    sidecar_path = grants.grants_file_path(live_store)
    assert sidecar_path.is_file()
    assert (sidecar_path.stat().st_mode & 0o777) == 0o600

    rc, _, _ = _run_grants_cli(
        [
            "grant",
            "--store-root",
            str(live_store.root),
            "--owner",
            "alice",
            "--version",
            sha,
            "--recipient",
            "https://mock.local/v1/chat/completions",
            "--model",
            "mock-model",
            "--preference-version",
            "pref-live-2",
            "--expires-at",
            "2099-12-31T00:00:00+00:00",
            "--free",
            "--json",
        ]
    )
    assert rc == 0
    # Unrelated live_store.save() overwrites index.json, never wiping sidecar grant.
    live_store.save()
    req = SimpleNamespace(app=api.app, state=SimpleNamespace())
    sources.bind_request(req)
    live_policy = sources.extraction_policy(
        live_store, "alice", {"source": {"source_id": f"upload:{sha}", "version": sha}}
    )
    assert live_policy["allowed"] is True and live_policy["preference_version"] == "pref-live-2"

    # Out-of-process revoke is immediately visible to live_store without restart.
    rc, _, _ = _run_grants_cli(
        [
            "revoke",
            "--store-root",
            str(live_store.root),
            "--owner",
            "alice",
            "--version",
            sha,
            "--reason",
            "live-revoked",
            "--json",
        ]
    )
    assert rc == 0
    revoked_policy = sources.extraction_policy(
        live_store, "alice", {"source": {"source_id": f"upload:{sha}", "version": sha}}
    )
    assert revoked_policy == {"allowed": False}

    # Browser has no self-grant API.
    assert api.post(f"{DRAFTS}/grants", json={}).status_code in (404, 405)


def test_evidence_real_broker_pb_report_and_fail_closed_conflicts():
    doc = {
        "source_id": "upload:" + "c" * 64,
        "version": "c" * 64,
        "page_count": 3,
        "pages": [
            {
                "page": 1,
                "text": (
                    "图表1：中证红利历史PB分位与市场风格。若流动性收紧，否则市场短期承压。"
                    "投资者需关注整体仓位风险与历史减仓节奏。"
                ),
            },
            {
                "page": 2,
                "text": (
                    "策略定义：标的为中证红利全收益指数，截至2024年12月末，近5年月度观察市净率PB与波动率。"
                    "PB(LF)分位为近60个月中PB小于等于当期的月数/60，包含当期。"
                    "其余模块满仓；PB分位达到80%时由100%减仓20个百分点，未触发时维持100%，下期执行。"
                ),
            },
            {
                "page": 3,
                "text": "免责声明：历史仓位回测仅供参考，满仓或空仓均不构成投资建议。",
            },
        ],
    }
    data_rule = {
        "market": "H00922.CSI",
        "strategy": "pb_lf_60_inclusive_full",
        "fields": ["pb", "volatility"],
        "end_month": "2024-12",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    manual_items = [
        {
            "kind": "chart",
            "page": 1,
            "locator": "图表1",
            "quote": "图表1：中证红利历史PB分位与市场风格。",
            "rule": "历史走势背景",
            "key": False,
        },
        {
            "kind": "formula",
            "page": 2,
            "locator": "策略定义",
            "quote": doc["pages"][1]["text"],
            "rule": "中证红利 60 月 PB 分位策略",
            "key": True,
            "data_rule": data_rule,
        },
        {
            "kind": "footnote",
            "page": 3,
            "locator": "免责声明",
            "quote": "免责声明：历史仓位回测仅供参考",
            "rule": "风险提示",
            "key": False,
        },
    ]

    def run_verify(pages_override=None):
        test_doc = dict(doc, pages=pages_override or doc["pages"])
        ctx = {
            "actor": "alice",
            "mode": "real",
            "draft": {"source": {"source_id": doc["source_id"], "version": doc["version"]}},
            "records": [],
            "now": "2026-12-30T00:00:00+00:00",
            "read_source": lambda _: test_doc,
        }
        res = evidence.apply("extract", {"items": manual_items}, ctx)
        ctx["records"].append({"id": "e1", "action": "extract", "mode": "real", "result": res})
        for entry in res["items"]:
            res = evidence.apply(
                "verify",
                {
                    "extract_id": "e1",
                    "item_id": entry["id"],
                    "decision": "confirmed",
                    "reason": "与真实研报原文一致",
                },
                ctx,
            )
            ctx["records"].append(
                {"id": entry["id"], "action": "verify", "mode": "real", "result": res}
            )
        return res

    # Real broker prose (no literal "UTC" or "H00922.CSI", unrelated "仓位"/"否则" prose) PASSES.
    passed = run_verify()
    assert passed["status"] == "complete" and not passed["gaps"]
    assert passed["data_rule"] == data_rule

    # Fail-closed on unquoted conflicts/negations anywhere in the PDF (including mid-clause negations).
    conflict_notes = [
        "注：该规则已废止。",
        "补充说明：实际计算不含当期。",
        "交易安排：改为当期执行。",
        "修正：未触发时维持80%。",
        "修正：未触发时不再维持100%。",
        "修正：未触发时不维持100%。",
        "修正：PB分位≥80%时不减仓。",
        "修正：不再由100%减仓20个百分点。",
        "修正：其余模块不再满仓。",
        "修正：PB分位达到80%时减仓30个百分点。",
        "注：并非其余模块满仓。",
    ]
    for conflict_text in conflict_notes:
        modified_pages = [
            doc["pages"][0],
            doc["pages"][1],
            {"page": 3, "text": doc["pages"][2]["text"] + " " + conflict_text},
        ]
        rejected = run_verify(modified_pages)
        assert rejected["status"] == "partial" and rejected["gaps"]
        assert "data_rule" not in rejected, conflict_text


def test_evidence_strategy_none_broker_report_and_manual_edit_delete():
    # Simulates 招商证券 行业轮动月报 (strategy=None, no literal "UTC" or ticker code).
    doc = {
        "source_id": "upload:" + "d" * 64,
        "version": "d" * 64,
        "page_count": 2,
        "pages": [
            {
                "page": 1,
                "text": "“预期共振”行业轮动模型八月最新推荐—行业轮动策略月报20260731",
            },
            {
                "page": 2,
                "text": "模型基于近12个月行业景气与动量信号，于2026年7月末输出八月行业推荐组合。",
            },
        ],
    }
    data_rule = {
        "market": "SW_L1",
        "fields": ["industry_score"],
        "end_month": "2026-07",
        "months": 12,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    ctx = {
        "actor": "alice",
        "mode": "real",
        "draft": {"source": {"source_id": doc["source_id"], "version": doc["version"]}},
        "records": [],
        "now": "2026-12-30T00:00:00+00:00",
        "read_source": lambda _: doc,
    }

    # Step 1: Register with a typo on page 2 -> offset == -1 gap.
    with_typo = evidence.apply(
        "extract",
        {
            "items": [
                {
                    "kind": "text",
                    "page": 1,
                    "locator": "标题",
                    "quote": "“预期共振”行业轮动模型八月最新推荐—行业轮动策略月报20260731",
                    "rule": "行业轮动月报",
                    "key": True,
                },
                {
                    "kind": "rule",
                    "page": 2,
                    "locator": "模型说明",
                    "quote": "错误拼写引文",
                    "rule": "月度行业打分",
                    "key": True,
                    "data_rule": data_rule,
                },
            ]
        },
        ctx,
    )
    assert with_typo["items"][1]["offset"] == -1
    assert any("引文与原页不符" in g["blocked"] for g in with_typo["gaps"])

    # Step 2: Replace (edit) mistyped item -> offset >= 0, confirm both -> status == "complete".
    fixed = evidence.apply(
        "extract",
        {
            "items": [
                {
                    "kind": "text",
                    "page": 1,
                    "locator": "标题",
                    "quote": "“预期共振”行业轮动模型八月最新推荐—行业轮动策略月报20260731",
                    "rule": "行业轮动月报",
                    "key": True,
                },
                {
                    "kind": "rule",
                    "page": 2,
                    "locator": "模型说明",
                    "quote": "模型基于近12个月行业景气与动量信号，于2026年7月末输出八月行业推荐组合。",
                    "rule": "月度行业打分",
                    "key": True,
                    "data_rule": data_rule,
                },
            ]
        },
        ctx,
    )
    assert all(item["offset"] >= 0 for item in fixed["items"])
    ctx["records"].append({"id": "e2", "action": "extract", "mode": "real", "result": fixed})
    latest = fixed
    for entry in fixed["items"]:
        latest = evidence.apply(
            "verify",
            {
                "extract_id": "e2",
                "item_id": entry["id"],
                "decision": "confirmed",
                "reason": "核对原页无误",
            },
            ctx,
        )
        ctx["records"].append(
            {"id": entry["id"], "action": "verify", "mode": "real", "result": latest}
        )
    assert latest["status"] == "complete" and not latest["gaps"]
    assert latest["data_rule"] == data_rule

    # Fail-closed for strategy=None when an unquoted page invalidates the rule.
    invalidated_doc = {
        **doc,
        "pages": [
            doc["pages"][0],
            {"page": 2, "text": doc["pages"][1]["text"] + " 注：该行业轮动规则已失效。"},
        ],
    }
    inv_ctx = {
        "actor": "alice",
        "mode": "real",
        "draft": {"source": {"source_id": doc["source_id"], "version": doc["version"]}},
        "records": [],
        "now": "2026-12-30T00:00:00+00:00",
        "read_source": lambda _: invalidated_doc,
    }
    raw_pair = [
        {
            "kind": "text",
            "page": 1,
            "locator": "标题",
            "quote": "“预期共振”行业轮动模型八月最新推荐—行业轮动策略月报20260731",
            "rule": "行业轮动月报",
            "key": True,
        },
        {
            "kind": "rule",
            "page": 2,
            "locator": "模型说明",
            "quote": "模型基于近12个月行业景气与动量信号，于2026年7月末输出八月行业推荐组合。",
            "rule": "月度行业打分",
            "key": True,
            "data_rule": data_rule,
        },
    ]
    inv_ext = evidence.apply("extract", {"items": raw_pair}, inv_ctx)
    inv_ctx["records"].append({"id": "e3", "action": "extract", "mode": "real", "result": inv_ext})
    inv_latest = inv_ext
    for entry in inv_ext["items"]:
        inv_latest = evidence.apply(
            "verify",
            {
                "extract_id": "e3",
                "item_id": entry["id"],
                "decision": "confirmed",
                "reason": "核对原页",
            },
            inv_ctx,
        )
        inv_ctx["records"].append(
            {"id": entry["id"], "action": "verify", "mode": "real", "result": inv_latest}
        )
    assert inv_latest["status"] == "partial" and inv_latest["gaps"]
    assert "data_rule" not in inv_latest


def test_rsi_page_image_endpoint_renders_png_and_enforces_account_isolation(m2a_api):
    api = m2a_api
    raw = _make_pdf_bytes(
        "Page 1: Dividend PB timing framework.",
        "Page 2: Rolling 60-month 80% threshold.",
    )
    uploaded = _ok(
        api.post(
            f"{DRAFTS}/uploads",
            files={"file": ("gf_dividend_20261106.pdf", raw, "application/pdf")},
        ),
        201,
    )
    draft = _ok(
        api.post(
            DRAFTS,
            json={
                "source_id": uploaded["source"]["source_id"],
                "version": uploaded["source"]["version"],
                "question": "Verify crisp PDF page PNG rendering",
                "as_of": "2026-10-31",
                "request_id": "img-draft-1",
            },
        ),
        201,
    )

    # Owner gets crisp PNG image with safe private cache headers.
    img_resp = api.get(f"{DRAFTS}/{draft['id']}/rsi/pages/1/image")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/png")
    assert img_resp.headers["cache-control"] == "private, max-age=300"
    assert img_resp.headers["x-content-type-options"] == "nosniff"
    assert img_resp.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(img_resp.content) > 200

    # Out-of-range pages return 404 cleanly.
    assert api.get(f"{DRAFTS}/{draft['id']}/rsi/pages/0/image").status_code == 404
    assert api.get(f"{DRAFTS}/{draft['id']}/rsi/pages/3/image").status_code == 404

    # Cross-account access fails closed (403/404).
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
    cross_resp = api.get(f"{DRAFTS}/{draft['id']}/rsi/pages/1/image")
    assert cross_resp.status_code in (403, 404)

    # Sample text-only draft returns 404 page_image_unavailable cleanly.
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}
    sample_draft = _ok(
        api.post(
            DRAFTS,
            json={
                "source_id": "rsi-sample",
                "version": "1",
                "question": "Sample text-only draft",
                "as_of": "2024-12-31",
                "request_id": "img-sample-1",
            },
        ),
        201,
    )
    sample_resp = api.get(f"{DRAFTS}/{sample_draft['id']}/rsi/pages/1/image")
    assert sample_resp.status_code == 404
    assert sample_resp.json()["error"]["code"] == "page_image_unavailable"
