"""Wave 5 Track 1 tests: GF real broker PB phrasing, gf_five_dim_dividend confirmation, and auto-chunked AGY Neon extraction."""

from __future__ import annotations

import hashlib
import json
import stat
import subprocess
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.discovery import news_center
from app.research_web.harness_registry.models import ResolvedHarnessSpec
from app.research_web.research_rsi import controls, evidence, grants, sources
from app.research_web.store import Store, StoreError

DRAFTS = "/api/research/research-drafts"
FUTURE_EXPIRY = "2099-12-31T00:00:00+00:00"
GF_P10_VERBATIM = "市净率取中证红利指数的市净率LF。滚动60个月分位，月末达到80%，下一个月空仓。"


def _make_pdf_bytes(*pages_text: str) -> bytes:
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


def _make_executable_stub(path: Path) -> Path:
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _agy_profile(binary: str, *, timeout_seconds: int | None = None) -> dict:
    profile = {
        "id": "builtin-agy",
        "harness_id": "builtin-agy",
        "name": "Antigravity",
        "kind": "local_cli",
        "adapter_type": "antigravity",
        "adapter": "antigravity",
        "enabled": True,
        "available": True,
        "fingpt_supported": True,
        "command": binary,
        "executable_path": binary,
        "resolved_command": binary,
        "model_entries": [
            {
                "id": "gemini-4-neon",
                "label": "Gemini Neon",
                "custom": False,
                "enabled": True,
                "favorite": False,
                "order": 0,
                "default_reasoning_effort": "high",
                "reasoning_levels": [
                    {"id": "low", "label": "Low", "model_id": "gemini-4-neon-low"},
                    {"id": "medium", "label": "Medium", "model_id": "gemini-4-neon-medium"},
                    {"id": "high", "label": "High", "model_id": "gemini-4-neon-high"},
                ],
            }
        ],
        "available_models": ["gemini-4-neon"],
        "hidden_models": [],
    }
    if timeout_seconds is not None:
        profile["timeout_seconds"] = timeout_seconds
    return profile


class _FakeHarnessRegistry:
    def __init__(self, profiles: dict[str, dict]):
        self._profiles = profiles

    def resolve_for_fingpt(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        reasoning_effort: str | None = None,
        require_ready: bool = True,
    ) -> ResolvedHarnessSpec:
        from app.research_web.harness_registry.models import HarnessRegistryError
        from app.research_web.harness_registry.store import _resolve_model_and_effort

        profile = self._profiles.get(str(harness_id or ""))
        if not profile:
            raise HarnessRegistryError("未找到外部 Harness", "harness_not_found", 404)
        concrete, base, effort = _resolve_model_and_effort(
            profile, str(model or ""), str(reasoning_effort or "")
        )
        return ResolvedHarnessSpec(
            harness_id=profile["id"],
            name=profile["name"],
            kind=profile["kind"],
            adapter=profile["adapter_type"],
            adapter_type=profile["adapter_type"],
            command=profile["command"],
            executable_path=profile["executable_path"],
            resolved_command=profile["resolved_command"],
            model=concrete,
            base_model=base,
            reasoning_effort=effort,
            timeout_seconds=int(profile.get("timeout_seconds") or 0),
            profile=profile,
        )


class _ScriptedPopen:
    """Mock subprocess.Popen supporting sequential multi-chunk responses, timeouts, and failures."""

    def __init__(self, handler):
        self._handler = handler
        self.calls: list[dict] = []
        self.killed_count = 0

    def __call__(self, argv, **kwargs):
        call_index = len(self.calls) + 1
        record = {"index": call_index, "argv": list(argv), **kwargs}
        self.calls.append(record)
        parent = self

        class _Proc:
            pid = 880000 + call_index
            returncode: int | None = None
            killed = False

            def poll(self):
                return self.returncode

            def communicate(self, input=None, timeout=None):
                if self.killed:
                    return "", ""
                record["stdin_input"] = input
                record["communicate_timeout"] = timeout
                stdin_obj = json.loads(str(input or "").strip())
                record["stdin_obj"] = stdin_obj
                content = stdin_obj["message"]["content"]
                user_json = content.split("\n\n", 1)[1]
                pages_payload = json.loads(user_json)
                record["pages"] = [p["page"] for p in pages_payload]
                outcome = parent._handler(call_index, pages_payload, record)
                if outcome.get("timeout"):
                    raise subprocess.TimeoutExpired(cmd=record["argv"], timeout=timeout or 1)
                self.returncode = int(outcome.get("returncode", 0))
                return str(outcome.get("stdout", "")), str(outcome.get("stderr", ""))

            def kill(self):
                self.killed = True
                parent.killed_count += 1
                self.returncode = -9

            def wait(self, timeout=None):
                return self.returncode if self.returncode is not None else -9

        return _Proc()


def _run_manual_verify(pages: list[dict], items: list[dict]) -> dict:
    doc = {
        "source_id": "upload:" + "f" * 64,
        "version": "f" * 64,
        "page_count": len(pages),
        "pages": pages,
    }
    ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": {"source_id": doc["source_id"], "version": doc["version"]}},
        "records": [],
        "now": "2026-12-30T08:00:00+00:00",
        "read_source": lambda _: doc,
    }
    res = evidence.apply("extract", {"items": items}, ctx)
    ctx["records"].append({"id": "ext1", "action": "extract", "mode": "real", "result": res})
    latest = res
    for entry in res["items"]:
        latest = evidence.apply(
            "verify",
            {
                "extract_id": "ext1",
                "item_id": entry["id"],
                "decision": "confirmed",
                "reason": "与研报原页逐字一致",
            },
            ctx,
        )
        ctx["records"].append(
            {"id": f"ver-{entry['id']}", "action": "verify", "mode": "real", "result": latest}
        )
    return latest


def _make_app(store: Store, registry) -> FastAPI:
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    app.state.research = SimpleNamespace(
        store=store,
        harness_registry=registry,
        report_workflows=SimpleNamespace(
            catalog=SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
        ),
    )
    app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}

    @app.exception_handler(StoreError)
    async def handle_store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    return app


def _stream_result_ok(items: list[dict]) -> str:
    return "\n".join(
        [
            json.dumps({"event": "turn_start", "turn": 1}),
            json.dumps(
                {
                    "event": "result",
                    "result": {
                        "status": "OK",
                        "response": json.dumps({"items": items}, ensure_ascii=False),
                        "error": "",
                    },
                },
                ensure_ascii=False,
            ),
        ]
    )


# ---- 1. Real Broker PB Phrasing (GF 2026-11-06 p.10 verbatim) ----


def test_gf_p10_verbatim_pb_rule_passes_m2a_variants():
    pages = [
        {
            "page": 1,
            "text": (
                "广发证券：红利指数择时研究框架探索—五维度绝对收益仓位管理（截至2026年10月）。"
                "宏观、估值、资金、波动、价量五类各占20%，等权配置。"
            ),
        },
        {
            "page": 2,
            "text": f"估值维度规则：{GF_P10_VERBATIM}",
        },
        {
            "page": 3,
            "text": (
                "风险提示：模型存在失效风险，满仓或空仓均不构成投资建议；非市净率指标详见其余章节。"
            ),
        },
    ]

    for params in (None, {"reduction": 0.2}, {"reduction": 1.0}):
        data_rule = {
            "market": "H00922.CSI",
            "strategy": "pb_lf_60_inclusive_full",
            "fields": ["pb"],
            "end_month": "2026-10",
            "months": 60,
            "frequency": "monthly",
            "decision": "month_end_utc",
        }
        if params is not None:
            data_rule["strategy_params"] = params
        items = [
            {
                "kind": "clause",
                "page": 1,
                "locator": "框架概览 · 五类各占20%",
                "quote": "截至2026年10月）。宏观、估值、资金、波动、价量五类各占20%，等权配置。",
                "rule": "五维度等权各占20%，样本截至2026年10月。",
                "key": True,
            },
            {
                "kind": "rule",
                "page": 2,
                "locator": "估值维度 · PB分位择时规则",
                "quote": GF_P10_VERBATIM,
                "rule": "中证红利市净率LF滚动60个月分位月末达到80%时下月空仓。",
                "key": True,
                "data_rule": data_rule,
            },
            {
                "kind": "footnote",
                "page": 3,
                "locator": "风险提示",
                "quote": "风险提示：模型存在失效风险",
                "rule": "常规历史回测风险提示。",
                "key": False,
            },
        ]
        verified = _run_manual_verify(pages, items)
        assert verified["status"] == "complete", params
        assert not verified["gaps"], params
        assert verified["data_rule"] == data_rule

    # Standalone 100%->80% broker phrasing with reduction=0.2 also passes cleanly.
    standalone_pages = [
        {
            "page": 1,
            "text": (
                "中证红利指数市净率LF滚动60个月分位，截至2026-10，月末达到80%，下月仓位100%->80%。"
            ),
        }
    ]
    standalone_rule = {
        "market": "H00922.CSI",
        "strategy": "pb_lf_60_inclusive_full",
        "strategy_params": {"reduction": 0.2},
        "fields": ["pb"],
        "end_month": "2026-10",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    standalone_verified = _run_manual_verify(
        standalone_pages,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "估值维度 · 仓位切换",
                "quote": standalone_pages[0]["text"],
                "rule": "市净率LF滚动60个月分位月末达到80%时下月由100%降至80%。",
                "key": True,
                "data_rule": standalone_rule,
            }
        ],
    )
    assert standalone_verified["status"] == "complete"
    assert standalone_verified["data_rule"] == standalone_rule


def test_gf_pb_negated_contradictory_missing_threshold_and_bad_params_fail_closed():
    base_rule = {
        "market": "H00922.CSI",
        "strategy": "pb_lf_60_inclusive_full",
        "strategy_params": {"reduction": 0.2},
        "fields": ["pb"],
        "end_month": "2026-10",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }

    # 1) Unquoted conflicts / negations anywhere in the PDF fail closed.
    conflict_notes = [
        "勘误：月末达到80%，下一个月不空仓。",
        "勘误：并非下一个月空仓。",
        "勘误：分位达到80%时不空仓。",
        "勘误：滚动60个月分位，月末达到70%，下一个月空仓。",
        "勘误：月末达到80%，改为当月空仓。",
        "注：该估值规则已作废。",
        "修正：改为滚动36个月分位。",
        "修正：PB分位达到80%时减仓30个百分点。",
    ]
    for conflict in conflict_notes:
        pages = [
            {"page": 1, "text": f"截至2026年10月，五类各占20%。{GF_P10_VERBATIM}"},
            {"page": 2, "text": f"补充说明：{conflict}"},
        ]
        items = [
            {
                "kind": "rule",
                "page": 1,
                "locator": "估值规则",
                "quote": pages[0]["text"],
                "rule": "中证红利PB分位择时",
                "key": True,
                "data_rule": base_rule,
            },
            {
                "kind": "footnote",
                "page": 2,
                "locator": "补充说明",
                "quote": "补充说明",
                "rule": "注记",
                "key": False,
            },
        ]
        rejected = _run_manual_verify(pages, items)
        assert rejected["status"] == "partial" and rejected["gaps"], conflict
        assert "data_rule" not in rejected, conflict

    # 2) Missing threshold or missing next-month action fails closed.
    incomplete_texts = [
        "截至2026年10月，市净率取中证红利指数的市净率LF。滚动60个月分位，月末触发信号，下一个月空仓。",
        "截至2026年10月，市净率取中证红利指数的市净率LF。滚动60个月分位，月末达到80%，提示估值偏高。",
        "截至2026年10月，市净率取中证红利指数的市净率LF。滚动60个月分位，月末达到80%，当月空仓。",
    ]
    for text in incomplete_texts:
        res = _run_manual_verify(
            [{"page": 1, "text": text}],
            [
                {
                    "kind": "rule",
                    "page": 1,
                    "locator": "不完整规则",
                    "quote": text,
                    "rule": "缺失要素",
                    "key": True,
                    "data_rule": base_rule,
                }
            ],
        )
        assert res["status"] == "partial" and res["gaps"], text
        assert "data_rule" not in res, text

    # 3) 100%->80% text contradicts reduction=1.0; bad strategy_params fail closed.
    pages_80 = [
        {
            "page": 1,
            "text": "中证红利指数市净率LF滚动60个月分位，截至2026-10，月末达到80%，下月仓位100%->80%。",
        }
    ]
    mismatch = _run_manual_verify(
        pages_80,
        [
            {
                "kind": "rule",
                "page": 1,
                "locator": "仓位切换",
                "quote": pages_80[0]["text"],
                "rule": "不匹配减仓幅度",
                "key": True,
                "data_rule": {**base_rule, "strategy_params": {"reduction": 1.0}},
            }
        ],
    )
    assert mismatch["status"] == "partial" and "data_rule" not in mismatch

    bad_params_list = [
        {"reduction": 0},
        {"reduction": -0.2},
        {"reduction": 1.2},
        {"reduction": True},
        {"threshold": 0.9},
        {"reduction": 0.2, "extra": 1},
    ]
    valid_pages = [{"page": 1, "text": f"截至2026年10月，五类各占20%。{GF_P10_VERBATIM}"}]
    for bad_params in bad_params_list:
        res = _run_manual_verify(
            valid_pages,
            [
                {
                    "kind": "rule",
                    "page": 1,
                    "locator": "估值规则",
                    "quote": valid_pages[0]["text"],
                    "rule": "非法参数",
                    "key": True,
                    "data_rule": {**base_rule, "strategy_params": bad_params},
                }
            ],
        )
        assert res["status"] == "partial" and "data_rule" not in res, bad_params


# ---- 2. gf_five_dim_dividend Rule Confirmation & Full-Page Fail-Closed ----


def test_gf_five_dim_dividend_confirmation_and_fail_closed_invalidation():
    pages = [
        {
            "page": 1,
            "text": (
                "广发证券：红利指数择时研究框架探索—五维度绝对收益仓位管理。"
                "标的为中证红利全收益指数(H00922.CSI)，截至2026年10月末，宏观、估值、资金、波动、价量五类各占20%等权。"
            ),
        },
        {
            "page": 2,
            "text": f"估值维度：{GF_P10_VERBATIM} 价量维度采用日频MFI(14)信号。",
        },
    ]
    full_rule = {
        "market": "H00922.CSI",
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["macro", "valuation", "crowding", "volatility", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 60,
            "mfi_oversold": 20.0,
            "active_only_equal_weight": False,
        },
        "fields": [
            "cpi_yoy",
            "cgb_1y_ytm",
            "pb",
            "dividend_fund_aum",
            "dividend_fund_share",
            "volatility",
            "market_return",
            "mfi_14",
        ],
        "end_month": "2026-10",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    subset_rule = {
        "market": "H00922.CSI",
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["valuation"],
            "active_only_equal_weight": True,
        },
        "fields": ["pb"],
        "end_month": "2026-10",
        "months": 60,
        "frequency": "monthly",
        "decision": "month_end_utc",
    }

    for rule in (full_rule, subset_rule):
        verified = _run_manual_verify(
            pages,
            [
                {
                    "kind": "clause",
                    "page": 1,
                    "locator": "五维度等权框架",
                    "quote": pages[0]["text"],
                    "rule": "中证红利五维度月度仓位管理框架。",
                    "key": True,
                    "data_rule": rule,
                },
                {
                    "kind": "rule",
                    "page": 2,
                    "locator": "估值与价量规则",
                    "quote": pages[1]["text"],
                    "rule": "估值60个月分位80%空仓与MFI(14)价量信号。",
                    "key": True,
                },
            ],
        )
        assert verified["status"] == "complete" and not verified["gaps"]
        assert verified["data_rule"] == rule

    # Invalid parameter types / bounds must fail closed.
    bad_params_cases = [
        {"unknown_key": 1},
        {"enabled_dimensions": []},
        {"enabled_dimensions": ["valuation", "valuation"]},
        {"enabled_dimensions": ["sentiment"]},
        {"pct_threshold": 0.0},
        {"pct_threshold": 1.5},
        {"pct_threshold": True},
        {"window_months": 0},
        {"window_months": 241},
        {"window_months": 60.5},
        {"window_months": True},
        {"mfi_oversold": -1.0},
        {"mfi_oversold": 101.0},
        {"mfi_oversold": False},
        {"active_only_equal_weight": "true"},
        {"active_only_equal_weight": 1},
    ]
    for bad_params in bad_params_cases:
        res = _run_manual_verify(
            pages,
            [
                {
                    "kind": "clause",
                    "page": 1,
                    "locator": "五维度等权框架",
                    "quote": pages[0]["text"],
                    "rule": "非法参数",
                    "key": True,
                    "data_rule": {**subset_rule, "strategy_params": bad_params},
                },
                {
                    "kind": "rule",
                    "page": 2,
                    "locator": "估值与价量规则",
                    "quote": pages[1]["text"],
                    "rule": "规则",
                    "key": True,
                },
            ],
        )
        assert res["status"] == "partial" and "data_rule" not in res, bad_params

    # Unquoted full-page invalidation / negation / contradiction must fail closed.
    full_page_conflicts = [
        "勘误声明：该五维度红利择时模型已失效。",
        "补充说明：不再采用等权配置。",
        "修订：月末信号改为当月空仓。",
        "修订：月末达到80%时下一个月不空仓。",
        "说明：该规则已作废。",
    ]
    for conflict in full_page_conflicts:
        conflict_pages = [
            pages[0],
            pages[1],
            {"page": 3, "text": f"附注：{conflict}"},
        ]
        res = _run_manual_verify(
            conflict_pages,
            [
                {
                    "kind": "clause",
                    "page": 1,
                    "locator": "五维度等权框架",
                    "quote": pages[0]["text"],
                    "rule": "五维度框架",
                    "key": True,
                    "data_rule": subset_rule,
                },
                {
                    "kind": "rule",
                    "page": 2,
                    "locator": "估值与价量规则",
                    "quote": pages[1]["text"],
                    "rule": "估值规则",
                    "key": True,
                },
                {
                    "kind": "footnote",
                    "page": 3,
                    "locator": "附注标题",
                    "quote": "附注",
                    "rule": "附注",
                    "key": False,
                },
            ],
        )
        assert res["status"] == "partial" and res["gaps"], conflict
        assert "data_rule" not in res, conflict


# ---- 3. Prompt Quality Addendum (#103) & Timeout Bump ----


def test_harness_default_timeout_and_prompt_quality_addendum(tmp_path):
    assert sources._HARNESS_DEFAULT_TIMEOUT == 180
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    registry = _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))})
    req = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(research=SimpleNamespace(store=store, harness_registry=registry))
        )
    )
    sources.bind_request(req)
    plan = sources._resolve_harness_execution(store, "harness://builtin-agy", "gemini-4-neon")
    assert plan["timeout_seconds"] == 180

    prompt = sources._build_extract_prompt()
    assert prompt == sources._PROMPT
    for required_token in (
        "页眉",
        "页脚",
        "页码",
        "水印",
        "免责声明",
        "乱码",
        "金[T融a工bl程e_...]",
        "rule/formula/table/chart/clause/citation/footnote",
        "禁止输出 text 或 reference",
        "表2 · 宏观视角择时风险收益",
        "估值维度 · PB分位择时规则",
        "逐字",
    ):
        assert required_token in prompt, required_token


# ---- 4. Auto-Chunked AGY Neon Extraction (10-Page PDF, Single Dispatch, Dedup, Failure) ----


def test_auto_chunked_agy_neon_10_page_pdf_single_dispatch_and_dedup(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    app = _make_app(store, _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}))

    page_texts = [
        f"GF Report Page {n}: dividend timing evidence clause #{n}." for n in range(1, 11)
    ]
    raw_pdf = _make_pdf_bytes(*page_texts)
    sha = hashlib.sha256(raw_pdf).hexdigest()

    def handler(call_idx, pages_payload, _record):
        out_items = [
            {
                "kind": "rule" if p["page"] % 2 == 1 else "clause",
                "page": p["page"],
                "locator": f"第{p['page']}页 · 策略条款",
                "quote": p["text"].strip(),
                "rule": f"第{p['page']}页核心投研结论。",
                "key": True,
            }
            for p in pages_payload
        ]
        # Inject an overlapping duplicate from page 4 inside chunk 2 to prove deduplication.
        if call_idx == 2:
            out_items.insert(
                0,
                {
                    "kind": "clause",
                    "page": 4,
                    "locator": "重复表注定位",
                    "quote": page_texts[3],
                    "rule": "重复条目应被去重。",
                    "key": True,
                },
            )
        return {"stdout": _stream_result_ok(out_items), "returncode": 0}

    scripted = _ScriptedPopen(handler)
    monkeypatch.setattr(sources.subprocess, "Popen", scripted)

    with TestClient(app) as client:
        assert (
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("gf-10p.pdf", raw_pdf, "application/pdf")},
            ).status_code
            == 201
        )
        draft = client.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "10页研报自动分段提取验收",
                "as_of": "2026-12-30",
                "request_id": "draft-10p",
            },
        ).json()
        grants.grant_extraction(
            store,
            owner="alice",
            version=sha,
            recipient="harness://builtin-agy",
            model="gemini-4-neon",
            preference_version="pref-chunk-10p",
            expires_at=FUTURE_EXPIRY,
            limit=500,
            upper_bound=100,
            fixed_charge=15,
            failure_charge=5,
        )

        res = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 0,
                "request_id": "extract-10p-default",
                "payload": {},
            },
        )
        assert res.status_code == 200
        record = res.json()["records"][-1]["result"]
        assert record["method"] == "ai"

        # Default chunk_pages=4 -> 3 sequential agy stream-json calls: [1..4], [5..8], [9..10].
        assert [c["pages"] for c in scripted.calls] == [
            [1, 2, 3, 4],
            [5, 6, 7, 8],
            [9, 10],
        ]
        for call in scripted.calls:
            assert call["stdin_obj"]["event"] == "user"
            assert call["stdin_obj"]["message"]["role"] == "user"
            assert "页眉" in call["stdin_obj"]["message"]["content"]

        # Deduplicated across chunks by (page, kind, quote), preserving exact chunk order and verbatim offsets.
        items = record["items"]
        assert len(items) == 10
        assert [item["page"] for item in items] == list(range(1, 11))
        assert all(item["offset"] >= 0 for item in items)
        assert items[3]["locator"] == "第4页 · 策略条款"  # kept first occurrence from chunk 1
        assert record["coverage"]["addressed"] == 10
        assert record["coverage"]["missing"] == []

        # Single dispatch() -> paid budget charged ONCE (15), never 3x!
        audit = controls.audit(store, "alice")["budget"]
        assert audit["charged"] == 15
        assert audit["reserved"] == 0
        assert len(audit["entries"]) == 1


def test_auto_chunked_agy_custom_chunk_pages_and_small_page_range_single_call(
    tmp_path, monkeypatch
):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    app = _make_app(store, _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}))

    page_texts = [f"GF Custom Chunk Page {n}" for n in range(1, 11)]
    raw_pdf = _make_pdf_bytes(*page_texts)
    sha = hashlib.sha256(raw_pdf).hexdigest()

    def handler(_call_idx, pages_payload, _record):
        return {
            "stdout": _stream_result_ok(
                [
                    {
                        "kind": "clause",
                        "page": p["page"],
                        "locator": f"第{p['page']}页",
                        "quote": p["text"].strip(),
                        "rule": f"第{p['page']}页要点。",
                        "key": True,
                    }
                    for p in pages_payload
                ]
            ),
            "returncode": 0,
        }

    scripted = _ScriptedPopen(handler)
    monkeypatch.setattr(sources.subprocess, "Popen", scripted)

    with TestClient(app) as client:
        assert (
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("gf-custom.pdf", raw_pdf, "application/pdf")},
            ).status_code
            == 201
        )
        draft = client.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "自定义分段与小范围单次提取",
                "as_of": "2026-12-30",
                "request_id": "draft-custom",
            },
        ).json()
        grants.grant_extraction(
            store,
            owner="alice",
            version=sha,
            recipient="harness://builtin-agy",
            model="gemini-4-neon",
            preference_version="pref-custom",
            expires_at=FUTURE_EXPIRY,
            free=True,
        )

        # 1) Explicit chunk_pages=3 -> 4 sequential calls: [1..3], [4..6], [7..9], [10].
        res_c3 = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 0,
                "request_id": "extract-chunk-3",
                "payload": {"chunk_pages": 3},
            },
        )
        assert res_c3.status_code == 200
        assert res_c3.json()["records"][-1]["result"]["chunk_pages"] == 3
        assert [c["pages"] for c in scripted.calls] == [
            [1, 2, 3],
            [4, 5, 6],
            [7, 8, 9],
            [10],
        ]

        # 2) Explicit small page_range=[2, 4] (3 pages <= 4) -> runs in 1 single call as before.
        scripted.calls.clear()
        res_small = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 1,
                "request_id": "extract-small-range",
                "payload": {"page_range": [2, 4]},
            },
        )
        assert res_small.status_code == 200
        assert [c["pages"] for c in scripted.calls] == [[2, 3, 4]]
        assert res_small.json()["records"][-1]["result"]["page_range"] == [2, 4]

        # 3) Invalid chunk_pages values fail closed with 422 and spawn zero subprocesses.
        scripted.calls.clear()
        for idx, bad_payload in enumerate(
            [
                {"chunk_pages": 0},
                {"chunk_pages": 7},
                {"chunk_pages": "4"},
                {"chunk_pages": True},
                {"chunk_pages": None},
                {"items": [{"kind": "clause"}], "chunk_pages": 2},
            ],
            1,
        ):
            bad = client.post(
                f"{DRAFTS}/{draft['id']}/rsi",
                json={
                    "action": "extract",
                    "expected_revision": 2,
                    "request_id": f"bad-chunk-{idx}",
                    "payload": bad_payload,
                },
            )
            assert bad.status_code == 422, bad_payload
        assert scripted.calls == []


def test_auto_chunked_agy_chunk2_timeout_failure_and_wall_clock_settle_failure_charge(
    tmp_path, monkeypatch
):
    store = Store(tmp_path / "store")
    store.save()
    agy_bin = _make_executable_stub(tmp_path / "agy")
    app = _make_app(store, _FakeHarnessRegistry({"builtin-agy": _agy_profile(str(agy_bin))}))

    page_texts = [f"GF Fail Page {n}" for n in range(1, 11)]
    raw_pdf = _make_pdf_bytes(*page_texts)
    sha = hashlib.sha256(raw_pdf).hexdigest()
    monkeypatch.setattr(sources, "_terminate_subprocess_group", lambda proc: proc.kill())

    with TestClient(app) as client:
        assert (
            client.post(
                f"{DRAFTS}/uploads",
                files={"file": ("gf-fail.pdf", raw_pdf, "application/pdf")},
            ).status_code
            == 201
        )
        draft = client.post(
            DRAFTS,
            json={
                "source_id": f"upload:{sha}",
                "version": sha,
                "question": "分段失败结算验收",
                "as_of": "2026-12-30",
                "request_id": "draft-fail",
            },
        ).json()
        grants.grant_extraction(
            store,
            owner="alice",
            version=sha,
            recipient="harness://builtin-agy",
            model="gemini-4-neon",
            preference_version="pref-fail",
            expires_at=FUTURE_EXPIRY,
            limit=500,
            upper_bound=100,
            fixed_charge=30,
            failure_charge=6,
        )

        # Case 1: Chunk 1 succeeds, chunk 2 times out -> extraction_failed, chunk 3 never runs, settles 6.
        def timeout_on_chunk2(call_idx, pages_payload, _record):
            if call_idx == 2:
                return {"timeout": True}
            return {
                "stdout": _stream_result_ok(
                    [
                        {
                            "kind": "clause",
                            "page": p["page"],
                            "locator": f"P{p['page']}",
                            "quote": p["text"].strip(),
                            "rule": "要点",
                            "key": True,
                        }
                        for p in pages_payload
                    ]
                ),
                "returncode": 0,
            }

        popen_timeout = _ScriptedPopen(timeout_on_chunk2)
        monkeypatch.setattr(sources.subprocess, "Popen", popen_timeout)

        res1 = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 0,
                "request_id": "fail-chunk2-timeout",
                "payload": {},
            },
        )
        assert res1.status_code == 200
        assert res1.json()["records"][-1]["result"]["status"] == "blocked"
        assert res1.json()["records"][-1]["result"]["items"] == []
        assert [c["pages"] for c in popen_timeout.calls] == [[1, 2, 3, 4], [5, 6, 7, 8]]
        assert popen_timeout.killed_count == 1
        audit1 = controls.audit(store, "alice")["budget"]
        assert audit1["charged"] == 6 and audit1["reserved"] == 0

        # Case 2: Chunk 1 succeeds, chunk 2 exits non-zero -> settles failure_charge (+6 = 12).
        def nonzero_on_chunk2(call_idx, pages_payload, _record):
            if call_idx == 2:
                return {"returncode": 1, "stderr": "chunk 2 error"}
            return {
                "stdout": _stream_result_ok(
                    [
                        {
                            "kind": "clause",
                            "page": p["page"],
                            "locator": f"P{p['page']}",
                            "quote": p["text"].strip(),
                            "rule": "要点",
                            "key": True,
                        }
                        for p in pages_payload
                    ]
                ),
                "returncode": 0,
            }

        popen_err = _ScriptedPopen(nonzero_on_chunk2)
        monkeypatch.setattr(sources.subprocess, "Popen", popen_err)

        res2 = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 1,
                "request_id": "fail-chunk2-nonzero",
                "payload": {},
            },
        )
        assert res2.status_code == 200
        assert res2.json()["records"][-1]["result"]["status"] == "blocked"
        assert [c["pages"] for c in popen_err.calls] == [[1, 2, 3, 4], [5, 6, 7, 8]]
        audit2 = controls.audit(store, "alice")["budget"]
        assert audit2["charged"] == 12 and audit2["reserved"] == 0

        # Case 3: Overall wall-clock guard expires after chunk 1 -> chunk 2 never spawns, settles +6 = 18.
        clock_now = [1000.0]
        monkeypatch.setattr(sources, "_monotonic", lambda: clock_now[0])

        def slow_chunk1(call_idx, pages_payload, _record):
            if call_idx == 1:
                clock_now[0] = 3000.0
            return {
                "stdout": _stream_result_ok(
                    [
                        {
                            "kind": "clause",
                            "page": p["page"],
                            "locator": f"P{p['page']}",
                            "quote": p["text"].strip(),
                            "rule": "要点",
                            "key": True,
                        }
                        for p in pages_payload
                    ]
                ),
                "returncode": 0,
            }

        popen_wall = _ScriptedPopen(slow_chunk1)
        monkeypatch.setattr(sources.subprocess, "Popen", popen_wall)

        res3 = client.post(
            f"{DRAFTS}/{draft['id']}/rsi",
            json={
                "action": "extract",
                "expected_revision": 2,
                "request_id": "fail-wall-clock",
                "payload": {},
            },
        )
        assert res3.status_code == 200
        assert res3.json()["records"][-1]["result"]["status"] == "blocked"
        assert [c["pages"] for c in popen_wall.calls] == [[1, 2, 3, 4]]
        audit3 = controls.audit(store, "alice")["budget"]
        assert audit3["charged"] == 18 and audit3["reserved"] == 0


def test_http_path_remains_intact_without_harness_chunking(tmp_path, monkeypatch):
    store = Store(tmp_path / "store")
    store.save()
    raw = _make_pdf_bytes(*[f"HTTP Page {n}" for n in range(1, 7)])
    saved = sources.save_upload(store, "alice", "http-6p.pdf", raw)
    sha = saved["upload"]["sha256"]
    doc = {
        "source_id": f"upload:{sha}",
        "version": sha,
        "page_count": 6,
        "pages": [{"page": n, "text": f"HTTP Page {n}"} for n in range(1, 7)],
    }
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(research=SimpleNamespace(store=store)))
    )
    sources.bind_request(req)

    grant = grants.grant_extraction(
        store,
        owner="alice",
        version=sha,
        recipient="https://mock.local/v1/chat/completions",
        model="mock-http",
        preference_version="pref-http-intact",
        expires_at=FUTURE_EXPIRY,
        free=True,
    )["grant"]

    calls: list[str] = []

    async def fake_resolve(_research):
        return ("https://mock.local/v1/chat/completions", "mock-http", "tok")

    async def fake_chat(*_args, **kwargs):
        calls.append(kwargs["user_prompt"])
        return {
            "items": [
                {
                    "kind": "clause",
                    "page": 1,
                    "locator": "第1页",
                    "quote": "HTTP Page 1",
                    "rule": "单次HTTP提取",
                    "key": True,
                }
            ]
        }

    monkeypatch.setattr(news_center, "_resolve_lightweight_model", fake_resolve)
    monkeypatch.setattr(news_center, "_call_chat_json", fake_chat)

    dispatched = Mock()
    items = sources.extract(store, "alice", doc, policy=grant, dispatch=dispatched)
    assert len(items) == 1
    assert len(calls) == 1  # HTTP path remains single-shot
    assert dispatched.call_count == 1

    # Oversized prompt still raises document_too_large on HTTP path without dispatching.
    big_doc = {
        **doc,
        "pages": [{"page": n, "text": "x" * 25_000} for n in range(1, 7)],
    }
    dispatched_big = Mock()
    with pytest.raises(StoreError) as exc_info:
        sources.extract(store, "alice", big_doc, policy=grant, dispatch=dispatched_big)
    assert exc_info.value.code == "document_too_large"
    assert dispatched_big.call_count == 0
