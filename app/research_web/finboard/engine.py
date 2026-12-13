"""Self-contained financial topic dashboard builder with visual and prose quality gates."""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

DASHBOARD_TEMPLATES: dict[str, dict[str, str]] = {
    "macro": {"title": "宏观经济与利率监测", "category": "宏观"},
    "markets": {"title": "跨资产市场概览", "category": "市场"},
    "valuation": {"title": "行业与个股估值分位", "category": "估值"},
    "company": {"title": "上市公司深度跟踪", "category": "公司"},
    "funds": {"title": "公募基金与 ETF 监控", "category": "基金"},
    "bonds": {"title": "利率债与可转债看板", "category": "固收"},
    "commodities": {"title": "大宗商品供需与库存", "category": "商品"},
    "portfolio": {"title": "组合净值与归因分析", "category": "组合"},
    "radar": {"title": "市场情绪与拥挤度雷达", "category": "情绪"},
    "research": {"title": "专题研究证据汇总", "category": "研究"},
    "cashflow": {"title": "现金流与资本开支追踪", "category": "财务"},
    "technology": {"title": "AI 与半导体供应链景气度", "category": "科技链"},
}

_CLICHE_PHRASES = (
    "综上所述",
    "毋庸置疑",
    "总而言之",
    "值得关注的是",
    "全面赋能",
    "显著提升",
    "delve into",
    "game-changer",
    "in conclusion",
)


@dataclass(frozen=True)
class DashboardCard:
    label: str
    value: str
    unit: str = ""
    delta: str = ""
    source: str = ""


@dataclass(frozen=True)
class DashboardChart:
    id: str
    title: str
    chart_type: str
    option: dict[str, Any]
    unit: str = ""
    source: str = ""


@dataclass(frozen=True)
class DashboardSpec:
    template: str
    title: str
    subtitle: str
    as_of: str
    sources: list[str]
    cards: list[DashboardCard] = field(default_factory=list)
    charts: list[DashboardChart] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DashboardAuditResult:
    passed: bool
    visual_issues: list[str]
    prose_issues: list[str]


def audit_dashboard(spec: DashboardSpec) -> DashboardAuditResult:
    """Run visual density/attribution (hallmark) and prose clarity (humanizer) gates."""
    visual_issues: list[str] = []
    prose_issues: list[str] = []

    if spec.template not in DASHBOARD_TEMPLATES:
        visual_issues.append(f"unknown_template:{spec.template}")
    if not spec.title.strip():
        visual_issues.append("missing_title")
    if not spec.as_of.strip():
        visual_issues.append("missing_as_of_timestamp")
    if not spec.sources:
        visual_issues.append("missing_data_source_attribution")
    if len(spec.cards) > 8:
        visual_issues.append("too_many_kpi_cards_max_8")
    if len(spec.charts) > 6:
        visual_issues.append("too_many_charts_max_6")
    for chart in spec.charts:
        if not chart.title.strip():
            visual_issues.append(f"chart_missing_title:{chart.id}")
        if not chart.source.strip() and not spec.sources:
            visual_issues.append(f"chart_missing_source:{chart.id}")

    all_text = " ".join([spec.title, spec.subtitle, *spec.notes]).lower()
    for phrase in _CLICHE_PHRASES:
        if phrase.lower() in all_text:
            prose_issues.append(f"cliche_detected:{phrase}")

    passed = not visual_issues and not prose_issues
    log.info(
        "finboard_dashboard_audited",
        template=spec.template,
        passed=passed,
        visual_issues=len(visual_issues),
        prose_issues=len(prose_issues),
    )
    return DashboardAuditResult(
        passed=passed, visual_issues=visual_issues, prose_issues=prose_issues
    )


def build_dashboard_html(spec: DashboardSpec) -> str:
    """Render an escaped, standalone HTML dashboard referencing DataHub provenance."""
    cards_html = "".join(
        (
            '<article class="kpi-card">'
            f'<div class="kpi-label">{html.escape(card.label)}</div>'
            f'<div class="kpi-value">{html.escape(card.value)}'
            f'<span class="kpi-unit">{html.escape(card.unit)}</span></div>'
            f'<div class="kpi-meta">{html.escape(card.delta)} '
            f"{html.escape(card.source)}</div>"
            "</article>"
        )
        for card in spec.cards
    )
    charts_html = "".join(
        (
            '<section class="chart-panel">'
            f"<h3>{html.escape(chart.title)}</h3>"
            f'<div class="chart-meta">单位：{html.escape(chart.unit or "原值")} · '
            f'来源：{html.escape(chart.source or ", ".join(spec.sources))}</div>'
            f'<div class="chart-canvas" id="chart-{html.escape(chart.id)}" '
            f'data-echarts-option="{html.escape(json.dumps(chart.option, ensure_ascii=False))}"></div>'
            "</section>"
        )
        for chart in spec.charts
    )
    notes_html = "".join(f"<li>{html.escape(note)}</li>" for note in spec.notes)
    sources_text = ", ".join(spec.sources) if spec.sources else "未注明"

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(spec.title)}</title>
<style>
  :root {{
    --canvas: #fafafa;
    --surface: #ffffff;
    --text: #111114;
    --muted: #6c6c78;
    --line: #e6e6eb;
    --color-well: #f3f3f5;
    --color-up: #dc2626;
    --color-down: #059669;
    --chart-s1: #111114;
    --chart-s2: #0369a1;
    --chart-s3: #047857;
    --chart-s4: #c2410c;
    --chart-s5: #6d28d9;
    --chart-s6: #be123c;
    --radius-md: 8px;
    --radius-lg: 12px;
    --space-2: 8px;
    --space-3: 12px;
    --space-4: 16px;
    --space-5: 20px;
    --space-6: 24px;
    --font-ui: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Segoe UI", "Microsoft YaHei", sans-serif;
    --font-num: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:not([data-theme="light"]) {{
      --canvas: #0a0a0c;
      --surface: #141418;
      --text: #f4f4f5;
      --muted: #8f8f9b;
      --line: #232329;
      --color-well: #1b1b21;
      --color-up: #f87171;
      --color-down: #34d399;
      --chart-s1: #f4f4f5;
      --chart-s2: #38bdf8;
      --chart-s3: #34d399;
      --chart-s4: #fb923c;
      --chart-s5: #a78bfa;
      --chart-s6: #fb7185;
    }}
  }}
  :root[data-theme="dark"] {{
    --canvas: #0a0a0c;
    --surface: #141418;
    --text: #f4f4f5;
    --muted: #8f8f9b;
    --line: #232329;
    --color-well: #1b1b21;
    --color-up: #f87171;
    --color-down: #34d399;
    --chart-s1: #f4f4f5;
    --chart-s2: #38bdf8;
    --chart-s3: #34d399;
    --chart-s4: #fb923c;
    --chart-s5: #a78bfa;
    --chart-s6: #fb7185;
  }}
  :root[data-market-color="intl"] {{
    --color-up: #059669;
    --color-down: #dc2626;
  }}
  :root[data-theme="dark"][data-market-color="intl"] {{
    --color-up: #34d399;
    --color-down: #f87171;
  }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: var(--font-ui); margin: 0; padding: var(--space-6); background: var(--canvas); color: var(--text); line-height: 1.5; }}
  header {{ margin-bottom: var(--space-5); border-bottom: 1px solid var(--line); padding-bottom: var(--space-3); }}
  h1 {{ margin: 0 0 6px; font-size: 20px; font-weight: 600; text-wrap: balance; }}
  .subtitle {{ color: var(--muted); font-size: 13px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: var(--space-3); margin-bottom: var(--space-5); }}
  .kpi-card {{ background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-lg); padding: var(--space-4); min-width: 0; }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-value {{ font-family: var(--font-num); font-variant-numeric: tabular-nums; font-size: 24px; font-weight: 600; margin: 6px 0; }}
  .kpi-unit {{ font-size: 12px; color: var(--muted); margin-left: 4px; font-weight: 400; }}
  .kpi-meta {{ font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; }}
  .charts-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: var(--space-4); }}
  .chart-panel {{ background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-lg); padding: var(--space-4); min-width: 0; }}
  .chart-panel h3 {{ margin: 0 0 4px; font-size: 15px; font-weight: 600; }}
  .chart-meta {{ font-size: 12px; color: var(--muted); margin-bottom: var(--space-3); }}
  .chart-canvas {{ min-height: 240px; background: var(--color-well); border-radius: var(--radius-md); padding: var(--space-2); }}
  footer {{ margin-top: var(--space-6); font-size: 12px; color: var(--muted); border-top: 1px solid var(--line); padding-top: var(--space-3); }}
</style>
</head>
<body data-template="{html.escape(spec.template)}">
  <header>
    <h1>{html.escape(spec.title)}</h1>
    <div class="subtitle">{html.escape(spec.subtitle)} · 截止：{html.escape(spec.as_of)}</div>
  </header>
  <section class="kpi-grid">{cards_html}</section>
  <main class="charts-grid">{charts_html}</main>
  <footer>
    <div>数据来源：{html.escape(sources_text)}</div>
    <ul>{notes_html}</ul>
  </footer>
</body>
</html>
"""
