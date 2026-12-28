"""Comprehensive tests for FinGPT Harness 1:1 citation numbering & provenance alignment."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.research_web.fingpt_harness.citations import (
    CITATION_DISCIPLINE_RULE,
    build_authoritative_source_ledger_block,
    build_citation_discipline_rule,
    reconcile_report_citations,
)
from app.research_web.fingpt_harness.collaboration import (
    build_lead_synthesis_instructions,
    build_lead_synthesis_prompt,
)
from app.research_web.fingpt_harness.events import (
    align_report_citations,
    append_source,
    empty_ledger,
    project_session_detail,
)
from app.research_web.fingpt_harness.orchestrator import (
    build_handoff_prompt,
    build_mode_instructions,
)


def _build_realistic_94_source_ledger() -> dict[str, Any]:
    """Build a realistic multi-turn / deep-research session ledger with S1..S94 sources.

    Matches the production failure mode:
    - S7 is an unrelated DataHub snapshot (`TSLA.US`)
    - S18 is CATL (`300750.SZ`) financials
    - S33 is BYD (`002594.SZ`) financials
    - S45 is CATL (`300750.SZ`) valuation
    - S62 is CNInfo annual report web source
    - S78 is internal research report document
    """
    ledger = empty_ledger()
    for i in range(1, 95):
        if i == 7:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="datahub",
                title="DataHub · get_stock_quote (TSLA.US)",
                provider="akshare",
                dataset_id="ds_tsla_quote_7",
                as_of="2026-12-26",
                excerpt="TSLA.US Tesla Inc 股价快照 收盘价 421.50 USD",
                query_group="个股行情",
                collab_branch_id="ch-01",
            )
        elif i == 18:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="datahub",
                title="DataHub · get_stock_financials (300750.SZ)",
                provider="tinysoft",
                dataset_id="ds_300750_fin_18",
                as_of="2026-09-30",
                excerpt="宁德时代 300750.SZ 2026Q3 营业收入 2830 亿元 毛利率 27.8% ROE 22.1%",
                query_group="财务报表",
                collab_branch_id="ch-02",
            )
        elif i == 33:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="datahub",
                title="DataHub · get_stock_financials (002594.SZ)",
                provider="tinysoft",
                dataset_id="ds_002594_fin_33",
                as_of="2026-09-30",
                excerpt="比亚迪 002594.SZ 2026Q3 营业收入 5120 亿元 毛利率 21.3%",
                query_group="财务报表",
                collab_branch_id="ch-02",
            )
        elif i == 45:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="datahub",
                title="DataHub · get_stock_valuation (300750.SZ)",
                provider="lixinger",
                dataset_id="ds_300750_val_45",
                as_of="2026-12-26",
                excerpt="宁德时代 300750.SZ PE-TTM 18.2x PB 3.9x 近五年分位 24%",
                query_group="个股估值",
                collab_branch_id="ch-03",
            )
        elif i == 62:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="web",
                title="宁德时代 2025 年年度报告全文",
                provider="cninfo.com.cn",
                url="https://www.cninfo.com.cn/new/disclosure/detail?stockCode=300750&announcementId=122001",
                excerpt="宁德时代新能源科技股份有限公司 2025 年年度报告 储能电池出货量",
                collab_branch_id="ch-04",
            )
        elif i == 78:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="document",
                title="动力电池出海与欧洲储能格局深度研报",
                provider="report_library",
                source_date="2026-11-15",
                excerpt="内部研报库 动力电池 储能 毛利率 欧洲工厂",
                collab_branch_id="ch-05",
            )
        else:
            append_source(
                ledger,
                turn_id="t1",
                source_kind="web" if i % 3 == 0 else "datahub",
                title=(
                    f"行业资讯快讯 #{i}"
                    if i % 3 == 0
                    else f"DataHub · get_stock_kline (0000{i:02d}.SZ)"
                ),
                provider="cls.cn" if i % 3 == 0 else "akshare",
                dataset_id=None if i % 3 == 0 else f"ds_kline_{i}",
                url=f"https://www.cls.cn/detail/{90000 + i}" if i % 3 == 0 else None,
                as_of="2026-12-26" if i % 3 != 0 else None,
                collab_branch_id=f"ch-0{(i % 5) + 1}",
            )
    return ledger


# ---------------------------------------------------------------------------
# (a) Prompt ledger injection format, prioritization & token/char budget cap
# ---------------------------------------------------------------------------


def test_prompt_ledger_injection_format_prioritization_and_budget_cap(tmp_path: Path) -> None:
    ledger = _build_realistic_94_source_ledger()
    ws_files = [
        {"path": "artifacts/valuation_comparison.csv", "size_bytes": 4200},
        {"path": "artifacts/roe_trend.chart.json", "size_bytes": 2100},
        {"path": "uploads/user_memo.pdf", "size_bytes": 12000},
    ]

    block = build_authoritative_source_ledger_block(
        ledger["sources"],
        workspace_files=ws_files,
        max_entries=20,
        max_chars=2400,
    )
    assert block
    assert len(block) <= 2400
    assert "严禁重新编号" in block
    assert "artifacts/valuation_comparison.csv" in block or "已按高信号优先级展示" in block

    # High-signal DataHub & document entries are prioritized and kept in monotonic [S#] order
    assert "[S18]" in block
    assert "[S33]" in block
    assert "[S45]" in block
    assert "[S78]" in block

    # Verify ascending [S#] order among rendered bullet lines
    import re

    bullet_nums = [
        int(m.group(1)) for line in block.splitlines() if (m := re.match(r"^- \[S(\d+)\]\s+", line))
    ]
    assert len(bullet_nums) >= 5
    assert bullet_nums == sorted(bullet_nums)
    assert len(bullet_nums) <= 20

    # Strict budget cap even with very small max_chars
    tight = build_authoritative_source_ledger_block(
        ledger["sources"],
        max_entries=10,
        max_chars=500,
    )
    assert tight
    assert len(tight) <= 500

    # Synthesis & mode instructions inject anti-renumbering rule
    assert CITATION_DISCIPLINE_RULE == build_citation_discipline_rule()
    synth_sys = build_lead_synthesis_instructions(workspace_dir=tmp_path)
    assert "严禁重编" in synth_sys
    synth_prompt = build_lead_synthesis_prompt(
        user_prompt="对比宁德时代与比亚迪盈利能力",
        plan_summary="分财务与估值两路研究",
        branches=[],
        branch_outputs={},
        sources=ledger["sources"],
        workspace_files=ws_files,
    )
    assert "唯一合法 `[S#]` 引用索引" in synth_prompt
    assert "[S18]" in synth_prompt

    mode_sys = build_mode_instructions(
        "deep",
        workspace_dir=tmp_path,
        existing_sources=ledger["sources"][:5],
    )
    assert "严禁重编" in mode_sys
    assert "[S1]" in mode_sys

    handoff = build_handoff_prompt(
        ledger,
        ws_files,
        prompt="继续核对欧洲储能毛利率",
    )
    assert "唯一合法 `[S#]` 引用索引" in handoff


# ---------------------------------------------------------------------------
# (b) Exact pass-through when citations already align with S1..SN
# ---------------------------------------------------------------------------


def test_exact_passthrough_when_citations_already_align() -> None:
    sources = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "DataHub · get_stock_financials (300750.SZ)",
            "provider": "tinysoft",
            "dataset_id": "ds_300750_fin",
            "as_of": "2026-09-30",
            "excerpt": "宁德时代 300750.SZ 毛利率 27.8%",
        },
        {
            "id": "S2",
            "source_kind": "web",
            "title": "理杏仁宁德时代估值页",
            "provider": "lixinger",
            "url": "https://www.lixinger.com/equity/300750/pe-ttm",
        },
        {
            "id": "S3",
            "source_kind": "document",
            "title": "工作区底稿 · artifacts/valuation_model.csv",
            "provider": "Workspace",
            "excerpt": "工作区底稿与复算 artifacts/valuation_model.csv",
        },
    ]

    report_no_legend = (
        "# 宁德时代深度研究\n\n"
        "2026Q3 毛利率维持 27.8% [S1]，当前 PE-TTM 处于历史低位 [S2]，"
        "DCF 敏感性复算详见 [S3]。\n"
    )
    res1 = reconcile_report_citations(report_no_legend, sources, allow_register=True)
    assert res1.text == report_no_legend
    assert res1.diverged_legend_detected is False
    assert res1.remapped == {}
    assert res1.registered_sources == []
    assert res1.stripped_out_of_range == []

    report_with_aligned_legend = (
        "# 宁德时代深度研究\n\n"
        "2026Q3 毛利率维持 27.8% [S1]，估值处于低位 [S2]，复算见 [S3]。\n\n"
        "### 来源\n"
        "- [S1] 宁德时代（300750.SZ）财务报表（DataHub）\n"
        "- [S2] 理杏仁宁德时代估值页（https://www.lixinger.com/equity/300750/pe-ttm）\n"
        "- [S3] 工作区底稿（artifacts/valuation_model.csv）\n"
    )
    res2 = reconcile_report_citations(report_with_aligned_legend, sources, allow_register=True)
    assert res2.text == report_with_aligned_legend
    assert res2.diverged_legend_detected is False
    assert res2.remapped == {}
    assert res2.registered_sources == []


# ---------------------------------------------------------------------------
# (c) Remapping when model invents a local [S1]..[S7] legend (S1..S94 ledger)
# ---------------------------------------------------------------------------


def test_remap_diverged_local_legend_to_authoritative_sources_and_register_artifact() -> None:
    ledger = _build_realistic_94_source_ledger()
    ws_files = [
        {"path": "artifacts/valuation_comparison.csv", "size_bytes": 3800},
        {"path": "artifacts/dcf_recalc.py", "size_bytes": 1900},
    ]

    # Model ignores S1..S94 and invents its own local [S1]..[S7] bibliography!
    # Crucially, [S7] in the model's report means workspace recalculation, whereas
    # S7 in the real ledger is TSLA.US quote!
    diverged_report = (
        "# 锂电双雄盈利与估值深度对比\n\n"
        "## 1. 核心财务对比\n"
        "宁德时代 2026Q3 毛利率达 27.8% [S1]，领先比亚迪的 21.3% [S2]；"
        "当前宁德时代 PE-TTM 仅 18.2x [S3]，储能出海订单持续验证 [S4][S5]。\n\n"
        "## 2. 复算结果\n"
        "详见盈利能力与估值敏感性底表 [S7]，综合财务与复算结论 [S1, S7]。\n\n"
        "### 7.1 来源与证据清单\n"
        "- [S1] 宁德时代（300750.SZ）2026Q3 财务报表（天软 DataHub）\n"
        "- [S2] 比亚迪（002594.SZ）2026Q3 财务报表（天软 DataHub）\n"
        "- [S3] 宁德时代（300750.SZ）PE-TTM 历史估值（理杏仁 DataHub）\n"
        "- [S4] 宁德时代 2025 年年度报告（https://www.cninfo.com.cn/new/disclosure/detail?stockCode=300750&announcementId=122001）\n"
        "- [S5] 动力电池出海与欧洲储能格局深度研报（内部研报库）\n"
        "- [S7] 工作区底稿与复算（`artifacts/valuation_comparison.csv`、`artifacts/dcf_recalc.py`）\n"
    )

    result = reconcile_report_citations(
        diverged_report,
        ledger["sources"],
        ledger=ledger,
        turn_id="turn-synth",
        workspace_files=ws_files,
    )

    assert result.diverged_legend_detected is True
    assert result.remapped["S1"] == "S18"
    assert result.remapped["S2"] == "S33"
    assert result.remapped["S3"] == "S45"
    assert result.remapped["S4"] == "S62"
    assert result.remapped["S5"] == "S78"
    assert result.remapped["S7"] == "S95"  # Newly registered clean document source!

    # Body citations rewritten 1:1 — zero mis-link to TSLA.US (S7)!
    assert "毛利率达 27.8% [S18]" in result.text
    assert "领先比亚迪的 21.3% [S33]" in result.text
    assert "PE-TTM 仅 18.2x [S45]" in result.text
    assert "持续验证 [S62][S78]" in result.text
    assert "估值敏感性底表 [S95]" in result.text
    assert "综合财务与复算结论 [S18][S95]" in result.text
    assert "[S7]" not in result.text

    # Newly registered document source persisted cleanly into ledger["sources"]
    assert len(result.registered_sources) == 1
    reg = result.registered_sources[0]
    assert reg["id"] == "S95"
    assert reg["source_kind"] == "document"
    assert reg["provider"] == "Workspace"
    assert "artifacts/valuation_comparison.csv" in reg["title"]
    assert any(s.get("id") == "S95" for s in ledger["sources"])
    assert ledger["next_source_number"] == 96

    # Legend lines updated to authoritative [S18]..[S95] without double-tagging URL inside legend
    assert "- [S18] 宁德时代（300750.SZ）" in result.text
    assert "- [S62] 宁德时代 2025 年年度报告" in result.text
    assert "[S62])" not in result.text
    assert "- [S95] 工作区底稿与复算" in result.text

    # Strict idempotency: running reconciliation a second time is an exact no-op!
    second = reconcile_report_citations(
        result.text,
        ledger["sources"],
        ledger=ledger,
        turn_id="turn-synth",
        workspace_files=ws_files,
    )
    assert second.text == result.text
    assert second.diverged_legend_detected is False
    assert second.remapped == {}
    assert second.registered_sources == []
    assert len(ledger["sources"]) == 95


def test_remap_markdown_table_legend_and_reuse_existing_document_source() -> None:
    ledger = empty_ledger()
    append_source(
        ledger,
        turn_id="t1",
        source_kind="datahub",
        title="DataHub · get_stock_quote (TSLA.US)",
        provider="akshare",
        dataset_id="ds_tsla_1",
    )
    append_source(
        ledger,
        turn_id="t1",
        source_kind="datahub",
        title="DataHub · get_stock_financials (600519.SH)",
        provider="tinysoft",
        dataset_id="ds_600519_fin",
        excerpt="贵州茅台 600519.SH 归母净利润",
    )
    append_source(
        ledger,
        turn_id="t1",
        source_kind="document",
        title="工作区底稿 · artifacts/maotai_dcf.csv",
        provider="Workspace",
        excerpt="artifacts/maotai_dcf.csv 自由现金流折现",
    )

    report = (
        "# 茅台研究\n\n"
        "营收稳健 [S1]，估值复算见 [S2]。\n\n"
        "## 数据来源\n"
        "| 编号 | 来源说明 |\n"
        "| --- | --- |\n"
        "| [S1] | 贵州茅台（600519.SH）财务报表 |\n"
        "| [S2] | 工作区底稿 artifacts/maotai_dcf.csv |\n"
    )
    res = reconcile_report_citations(report, ledger["sources"], ledger=ledger, turn_id="t1")
    assert res.diverged_legend_detected is True
    assert res.remapped == {"S1": "S2", "S2": "S3"}
    assert res.registered_sources == []  # Reused existing S3 document source!
    assert "营收稳健 [S2]，估值复算见 [S3]。" in res.text
    assert "| [S2] | 贵州茅台（600519.SH）财务报表 |" in res.text
    assert "| [S3] | 工作区底稿 artifacts/maotai_dcf.csv |" in res.text


# ---------------------------------------------------------------------------
# (d) Code-block safety, out-of-range handling & malformed input fallback
# ---------------------------------------------------------------------------


def test_code_blocks_inline_code_and_out_of_range_citations_are_safe() -> None:
    sources = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "DataHub · get_stock_financials (600519.SH)",
            "provider": "tinysoft",
            "dataset_id": "ds_600519_fin",
        },
        {
            "id": "S2",
            "source_kind": "web",
            "title": "理杏仁估值",
            "url": "https://www.lixinger.com/equity/600519/pe-ttm",
        },
    ]

    md = (
        "# 核验报告\n\n"
        "有效引用 [S1] 保留，但越界引用 [S99] 必须清理，混合引用 [S1, S88] 仅保留有效部分。\n\n"
        "行内代码中的 `[S99]` 和 ``[S7]`` 以及代码块内的模拟清单绝不能被改动：\n\n"
        "```markdown\n"
        "### 来源\n"
        "- [S7] 工作区底稿 (artifacts/fake.csv)\n"
        "正文示例 [S7] 与越界 [S99]\n"
        "```\n\n"
        "~~~python\n"
        'TAG = "[S99]"\n'
        "~~~\n\n"
        "Markdown 链接本身 [S99](https://example.com/keep) 不被误伤。\n"
        "    - 缩进子项保留缩进 [S99] 且不塌陷。\n"
    )

    res = reconcile_report_citations(md, sources, allow_register=False)
    assert "有效引用 [S1] 保留" in res.text
    assert "但越界引用 必须清理" in res.text or "但越界引用必须清理" in res.text
    assert "混合引用 [S1] 仅保留有效部分。" in res.text
    assert "S99" in res.stripped_out_of_range
    assert "S88" in res.stripped_out_of_range

    # Inline code and fenced code blocks completely untouched
    assert "`[S99]`" in res.text
    assert "``[S7]``" in res.text
    assert "- [S7] 工作区底稿 (artifacts/fake.csv)" in res.text
    assert "正文示例 [S7] 与越界 [S99]" in res.text
    assert 'TAG = "[S99]"' in res.text
    # Markdown link with [S99] text preserved
    assert "[S99](https://example.com/keep)" in res.text
    # Indentation preserved
    assert "\n    - 缩进子项保留缩进" in res.text
    # Idempotent
    assert align_report_citations(res.text, sources) == res.text


def test_malformed_inputs_never_crash_and_fallback_safely() -> None:
    # None / empty / non-list / malformed source items
    assert align_report_citations("", []) == ""
    assert align_report_citations("正文 [S1]", []) == "正文 [S1]"
    res_none = reconcile_report_citations("正文 [S1]", None)
    assert res_none.text == "正文 [S1]"
    assert res_none.sources == []

    malformed_sources: list[Any] = [
        None,
        "bad-entry",
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": None,
            "url": 12345,
            "citation_index": "bad",
        },
        {"id": "S2", "source_kind": "web", "title": "有效来源", "url": "https://example.com/a"},
    ]
    res_mal = reconcile_report_citations("测试 [S2] 和越界 [S55]。", malformed_sources)
    assert "[S2]" in res_mal.text
    assert "[S55]" not in res_mal.text

    # Unclosed fenced code block does not crash or stall
    unclosed = "正文 [S2]\n```python\nx = '[S99]'\n"
    res_unclosed = reconcile_report_citations(unclosed, malformed_sources)
    assert "x = '[S99]'" in res_unclosed.text


# ---------------------------------------------------------------------------
# (e) Integration with FinGPT harness projection (`project_session_detail`)
# ---------------------------------------------------------------------------


def test_project_session_detail_reconciles_legacy_diverged_report_without_mutating_ledger() -> None:
    ledger = _build_realistic_94_source_ledger()
    original_source_count = len(ledger["sources"])
    ledger["messages"].append(
        {
            "id": "assistant-t1",
            "turn_id": "t1",
            "role": "assistant",
            "streaming": False,
            "text": (
                "# 宁德时代深度报告\n\n"
                "毛利率 27.8% [S1]，复算敏感性表见 [S7]，非法越界 [S120]。\n\n"
                "### 来源\n"
                "- [S1] 宁德时代 300750.SZ 财务报表（DataHub）\n"
                "- [S7] 工作区底稿与复算（artifacts/valuation_comparison.csv）\n"
            ),
        }
    )

    row = {
        "id": "sess-align-01",
        "title": "宁德时代研究",
        "harness_id": "codex",
        "harness_name": "Codex",
        "model": "gpt-5.4",
        "research_mode": "deep",
        "status": "completed",
        "created_at": 1700000000.0,
        "updated_at": 1700000010.0,
    }
    ws_files = [
        {
            "path": "artifacts/valuation_comparison.csv",
            "name": "valuation_comparison.csv",
            "category": "artifacts",
            "size_bytes": 1024,
            "mime_type": "text/csv",
            "modified_at": 1700000005.0,
        }
    ]

    detail = project_session_detail(row, ledger, ws_files)
    msg_text = detail["messages"][0]["text"]
    projected_sources = detail["sources"]
    projected_by_id = {s["id"]: s for s in projected_sources}

    # Projection aligns 1:1 AND exposes S95 in projected sources so superscript ⁹⁵ resolves cleanly
    assert "毛利率 27.8% [S18]" in msg_text
    assert "复算敏感性表见 [S95]" in msg_text
    assert "[S7]" not in msg_text
    assert "[S120]" not in msg_text
    assert "S95" in projected_by_id
    assert projected_by_id["S95"]["source_kind"] == "document"
    assert "artifacts/valuation_comparison.csv" in projected_by_id["S95"]["title"]

    # Caller's in-memory ledger was NOT mutated by read-only projection
    assert len(ledger["sources"]) == original_source_count
    assert "[S7]" in ledger["messages"][0]["text"]


@pytest.mark.asyncio
async def test_outline_subagent_synthesis_injects_authoritative_ledger_and_reconciles(
    tmp_path: Path,
) -> None:
    """End-to-end check on subagents.run_outline_parallel_turn: prompt injection + reconciliation."""
    from app.research_web.fingpt_harness.adapters.base import AdapterEvent
    from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
    from app.research_web.fingpt_harness.subagents import run_confirmed_outline_turn
    from app.research_web.store import Store

    captured_prompts: dict[str, str] = {}
    captured_sys: dict[str, str] = {}

    class _FakeRegistry:
        def resolve_for_execution(
            self, harness_id: str, model: str | None = None, **_: Any
        ) -> dict[str, Any]:
            return {
                "id": harness_id,
                "name": "Codex CLI",
                "adapter_type": "codex",
                "effective_model": model or "gpt-5.4",
                "effective_reasoning_effort": "",
                "effective_transport": "cli",
                "command": "codex",
                "executable_path": "codex",
                "args": [],
                "input_mode": "stdin",
                "model_flag": "--model",
                "endpoint_url": "",
                "available": True,
                "fingpt_supported": True,
            }

    class _ScriptedAdapter:
        async def stream_turn(self, ctx: Any):
            captured_prompts[ctx.turn_id] = ctx.prompt
            captured_sys[ctx.turn_id] = ctx.system_instructions
            if ctx.turn_id.endswith("-synthesis"):
                # Simulate a synthesis model that STILL invents local [S1]..[S2] even after prompt injection
                yield AdapterEvent(
                    "answer_final",
                    {
                        "text": (
                            "# 最终深度研报\n\n"
                            "宁德时代毛利率 27.8% [S1]，复算底表见 [S2]。\n\n"
                            "### 参考来源\n"
                            "- [S1] 宁德时代（300750.SZ）财务报表（DataHub）\n"
                            "- [S2] 工作区底稿与复算（artifacts/calc.csv）\n"
                        )
                    },
                )
                return

            # Chapter subagents collect real sources: first TSLA.US (S1), then 300750.SZ (S2)
            if "ch-01" in ctx.turn_id:
                yield AdapterEvent(
                    "tool_result",
                    {
                        "call_id": "tc-tsla",
                        "tool_name": "mcp__rwb-datahub__get_stock_quote",
                        "arguments": {"symbol": "TSLA.US"},
                        "status": "completed",
                        "result": {
                            "dataset_id": "ds_tsla_q",
                            "title": "DataHub · get_stock_quote (TSLA.US)",
                            "provider": "akshare",
                            "as_of": "2026-12-26",
                        },
                    },
                )
                yield AdapterEvent("answer_final", {"text": "章节 1 完成。"})
            else:
                (ctx.workspace_dir / "artifacts" / "calc.csv").write_text(
                    "ticker,gm\n300750.SZ,27.8\n", encoding="utf-8"
                )
                yield AdapterEvent(
                    "tool_result",
                    {
                        "call_id": "tc-catl",
                        "tool_name": "mcp__rwb-datahub__get_stock_financials",
                        "arguments": {"symbol": "300750.SZ"},
                        "status": "completed",
                        "result": {
                            "dataset_id": "ds_catl_fin",
                            "title": "DataHub · get_stock_financials (300750.SZ)",
                            "provider": "tinysoft",
                            "as_of": "2026-09-30",
                        },
                    },
                )
                yield AdapterEvent("answer_final", {"text": "章节 2 完成。"})

    store = Store(tmp_path / "sessions_outline_align")
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _ScriptedAdapter(),
    )
    created = orch.create_session(harness_id="builtin-codex", model="gpt-5.4", mode="deep")
    sid = created["id"]
    session_root = store.directory(sid)
    ledger = orch.ledgers.load(sid, session_root)
    turn_id = "turn-outline-align-1"
    turn_meta = {
        "turn_id": turn_id,
        "turn_kind": "standard",
        "harness_id": "builtin-codex",
        "harness_name": "Codex CLI",
        "model": "gpt-5.4",
        "mode": "deep",
        "status": "running",
    }
    ledger["turns"].append(turn_meta)
    ledger["messages"].append(
        {
            "id": f"assistant-{turn_id}",
            "turn_id": turn_id,
            "role": "assistant",
            "text": "",
            "streaming": True,
        }
    )
    orch.ledgers.save(sid, session_root, ledger)

    lead_spec = _FakeRegistry().resolve_for_execution("builtin-codex", "gpt-5.4")
    await run_confirmed_outline_turn(
        orch,
        sid=sid,
        turn_id=turn_id,
        confirmed_outline={
            "chapters": ["1. 海外对标与特斯拉行情", "2. 宁德时代盈利与估值复算"],
            "supplement_note": "",
        },
        base_context_prompt="深度研究宁德时代",
        lead_spec=lead_spec,
        turn_meta=turn_meta,
        effective_mode="deep",
        effective_deep=True,
        effective_as_of="2026-12-26",
        explicit_skills_block="",
    )

    synth_turn_key = f"{turn_id}-synthesis"
    assert synth_turn_key in captured_prompts
    # 1. Prompt layer injected authoritative source ledger + anti-renumbering rule
    assert "唯一合法 `[S#]` 引用索引" in captured_prompts[synth_turn_key]
    assert "300750.SZ" in captured_prompts[synth_turn_key]
    assert "严禁重编" in captured_sys[synth_turn_key]

    # 2. Post-processing layer remapped local [S1]->CATL, registered artifacts/calc.csv as S3
    detail = orch.detail(sid)
    final_msg = detail["messages"][-1]["text"]
    by_id = {s["id"]: s for s in detail["sources"]}
    catl_id = next(s["id"] for s in detail["sources"] if s.get("dataset_id") == "ds_catl_fin")
    doc_id = next(
        s["id"]
        for s in detail["sources"]
        if s.get("source_kind") == "document" and "calc.csv" in str(s.get("title") or "")
    )
    assert f"毛利率 27.8% [{catl_id}]" in final_msg
    assert f"复算底表见 [{doc_id}]" in final_msg
    assert by_id[doc_id]["provider"] == "Workspace"

    await orch.close()


def test_headingless_trailing_legend_and_purified_source_gap_handling() -> None:
    # Ledger has gaps (S1, S3, S6) as happens after deduplicate_sources purifies error/meta sources
    sources = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "DataHub · get_stock_quote (TSLA.US)",
            "provider": "akshare",
            "dataset_id": "ds_tsla",
        },
        {
            "id": "S3",
            "source_kind": "datahub",
            "title": "DataHub · get_stock_financials (300750.SZ)",
            "provider": "tinysoft",
            "dataset_id": "ds_catl_fin",
            "excerpt": "宁德时代 300750.SZ 毛利率 27.8%",
        },
        {
            "id": "S6",
            "source_kind": "web",
            "title": "理杏仁宁德时代 PE 估值",
            "provider": "lixinger",
            "url": "https://www.lixinger.com/equity/300750/pe-ttm",
        },
    ]

    md = (
        "# 宁德时代快评\n\n"
        "公司毛利率表现亮眼 [S1]，估值具备安全边际 [S2]，另有失效引用 [S4] 与复算表 [S7]。\n\n"
        "---\n"
        "- [S1] 宁德时代（300750.SZ）财务报表（DataHub）\n"
        "- [S2] 理杏仁宁德时代 PE 估值（https://www.lixinger.com/equity/300750/pe-ttm）\n"
        "- [S7] 工作区底稿与复算（artifacts/recalc.csv）\n"
    )
    res = reconcile_report_citations(md, sources, allow_register=True)
    assert res.diverged_legend_detected is True
    assert res.remapped == {"S1": "S3", "S2": "S6"}
    assert "S4" in res.stripped_out_of_range
    assert "公司毛利率表现亮眼 [S3]" in res.text
    assert "估值具备安全边际 [S6]" in res.text
    assert "复算表 [S7]" in res.text  # max existing is S6, so registered workspace doc becomes S7!
    assert "[S4]" not in res.text
    assert len(res.registered_sources) == 1
    assert res.registered_sources[0]["id"] == "S7"
    assert res.registered_sources[0]["source_kind"] == "document"

    # Re-running on reconciled output is strictly idempotent
    res_again = reconcile_report_citations(res.text, res.sources, allow_register=True)
    assert res_again.text == res.text
    assert res_again.diverged_legend_detected is False
