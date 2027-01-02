"""LangAlpha-style sandboxed interactive HTML dashboard compiler (`/html-report`).

Generates deterministic, completely self-contained interactive HTML documents:
- Zero external CDN links, zero external fonts, zero `eval` / `Function` / `document.write`.
- Clean graphite/amber editorial palette supporting both `light` and `dark` themes.
- Strict XSS hardening: all HTML fragments escaped via `html.escape(..., quote=True)`,
  and structured payload serialized into `<script type="application/json">` with
  `</script>` breakout neutralization (`<`, `>`, `&`, U+2028, U+2029).
- Interactive vanilla JS (DOM `textContent` updates only): clickable SVG event markers,
  metric category/search filtering, and citation detail inspector.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
from typing import Any

log = logging.getLogger(__name__)

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _safe_json_for_script(data: Any) -> str:
    """Serialize JSON safely for embedding inside `<script type='application/json'>`."""
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _slugify(value: str) -> str:
    cleaned = _SLUG_RE.sub("-", value.strip().lower()).strip("-")
    return cleaned[:36] or "dashboard"


def _coerce_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _normalize_price_series(
    price_series: list[dict[str, Any]] | None,
    conviction_score: int,
) -> list[dict[str, Any]]:
    if price_series:
        normalized: list[dict[str, Any]] = []
        for idx, pt in enumerate(price_series[:120]):
            if not isinstance(pt, dict):
                continue
            date_str = str(pt.get("date") or pt.get("label") or f"T+{idx}").strip()[:32]
            value = _coerce_float(pt.get("value", pt.get("nav", pt.get("close", 100.0))), 100.0)
            normalized.append({"date": date_str, "value": round(value, 4)})
        if normalized:
            return normalized
    base = 100.0
    drift = (conviction_score - 50) * 0.12
    return [
        {"date": "D-4", "value": round(base - drift * 1.1, 2)},
        {"date": "D-3", "value": round(base - drift * 0.5, 2)},
        {"date": "D-2", "value": round(base + drift * 0.2, 2)},
        {"date": "D-1", "value": round(base + drift * 0.7, 2)},
        {"date": "D0", "value": round(base + drift * 1.3, 2)},
    ]


def _normalize_events(
    events: list[dict[str, Any]] | None,
    series: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if events:
        result: list[dict[str, Any]] = []
        for idx, ev in enumerate(events[:40]):
            if not isinstance(ev, dict):
                continue
            date_str = str(ev.get("date") or series[min(idx, len(series) - 1)]["date"])[:32]
            result.append(
                {
                    "id": f"ev-{idx + 1}",
                    "date": date_str,
                    "title": str(ev.get("title") or f"事件 {idx + 1}")[:120],
                    "impact": str(ev.get("impact") or "neutral")[:32],
                    "detail": str(ev.get("detail") or ev.get("summary") or "")[:600],
                }
            )
        if result:
            return result
    anchor = series[-1]["date"] if series else "D0"
    return [
        {
            "id": "ev-1",
            "date": anchor,
            "title": "工作区论点快照基线",
            "impact": "checkpoint",
            "detail": "基于当前工作区持久论点、失效条件与并行子代理汇总生成的基线事件点。",
        }
    ]


def _normalize_metrics(
    metrics: list[dict[str, Any]] | None,
    workspace_snapshot: dict[str, Any],
) -> list[dict[str, Any]]:
    if metrics:
        out: list[dict[str, Any]] = []
        for idx, m in enumerate(metrics[:40]):
            if not isinstance(m, dict):
                continue
            out.append(
                {
                    "id": f"met-{idx + 1}",
                    "label": str(m.get("label") or f"指标 {idx + 1}")[:80],
                    "value": str(m.get("value") if m.get("value") is not None else "--")[:60],
                    "category": str(m.get("category") or "核心")[:40],
                    "note": str(m.get("note") or "")[:200],
                }
            )
        if out:
            return out

    subagents = workspace_snapshot.get("subagent_runs") or []
    artifacts = workspace_snapshot.get("artifacts") or []
    total_tokens = sum(int(s.get("tokens_used") or 0) for s in subagents if isinstance(s, dict))
    total_tools = sum(int(s.get("tool_calls_count") or 0) for s in subagents if isinstance(s, dict))
    return [
        {
            "id": "met-1",
            "label": "论点置信度",
            "value": f"{int(workspace_snapshot.get('conviction_score', 50))}/100",
            "category": "论点",
            "note": "主观/量化综合置信评分",
        },
        {
            "id": "met-2",
            "label": "并行子代理数",
            "value": str(len(subagents)),
            "category": "执行",
            "note": f"累计工具调用 {total_tools} 次",
        },
        {
            "id": "met-3",
            "label": "累计 Token 消耗",
            "value": f"{total_tokens:,}",
            "category": "执行",
            "note": "按需技能路由控制上下文预算",
        },
        {
            "id": "met-4",
            "label": "持久化产物数",
            "value": str(len(artifacts)),
            "category": "资产",
            "note": "跨会话保留笔记、快照与脚本",
        },
    ]


def _normalize_citations(
    citations: list[dict[str, Any]] | None,
    workspace_snapshot: dict[str, Any],
) -> list[dict[str, Any]]:
    if citations:
        out: list[dict[str, Any]] = []
        for idx, c in enumerate(citations[:50]):
            if not isinstance(c, dict):
                continue
            out.append(
                {
                    "id": str(c.get("id") or f"cite-{idx + 1}")[:40],
                    "source": str(c.get("source") or "工作区证据")[:120],
                    "as_of": str(c.get("as_of") or "")[:32],
                    "excerpt": str(c.get("excerpt") or c.get("summary") or "")[:600],
                }
            )
        if out:
            return out

    derived: list[dict[str, Any]] = []
    for idx, sub in enumerate(workspace_snapshot.get("subagent_runs") or []):
        if isinstance(sub, dict) and sub.get("findings_summary"):
            derived.append(
                {
                    "id": f"sub-{idx + 1}",
                    "source": f"子代理 · {sub.get('role') or 'analyst'!s}",
                    "as_of": str(sub.get("updated_at") or "")[:19],
                    "excerpt": str(sub.get("findings_summary"))[:600],
                }
            )
    if not derived:
        derived.append(
            {
                "id": "cite-ws",
                "source": f"工作区快照 · {workspace_snapshot.get('title') or '未命名'}",
                "as_of": str(workspace_snapshot.get("updated_at") or "")[:19],
                "excerpt": str(workspace_snapshot.get("thesis_statement") or "暂无显式引证摘要")[
                    :600
                ],
            }
        )
    return derived


def _build_svg_chart(
    series: list[dict[str, Any]],
    events: list[dict[str, Any]],
) -> str:
    """Render a deterministic inline SVG curve with clickable event markers."""
    width = 680
    height = 220
    pad_l = 48
    pad_r = 24
    pad_t = 22
    pad_b = 34
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    values = [pt["value"] for pt in series]
    min_v = min(values) if values else 0.0
    max_v = max(values) if values else 1.0
    if abs(max_v - min_v) < 1e-9:
        min_v -= 1.0
        max_v += 1.0

    n = len(series)
    coords: list[tuple[float, float, dict[str, Any]]] = []
    for idx, pt in enumerate(series):
        x = pad_l + (plot_w * idx / max(1, n - 1)) if n > 1 else pad_l + plot_w / 2.0
        ratio = (pt["value"] - min_v) / (max_v - min_v)
        y = pad_t + plot_h * (1.0 - ratio)
        coords.append((round(x, 2), round(y, 2), pt))

    polyline_pts = " ".join(f"{x},{y}" for x, y, _ in coords)
    area_pts = (
        f"{coords[0][0]},{pad_t + plot_h} {polyline_pts} {coords[-1][0]},{pad_t + plot_h}"
        if coords
        else ""
    )

    date_to_coord = {pt["date"]: (x, y) for x, y, pt in coords}
    markers_svg: list[str] = []
    for idx, ev in enumerate(events):
        cx, cy = date_to_coord.get(ev["date"], coords[min(idx, len(coords) - 1)][:2])
        ev_id_esc = html.escape(ev["id"], quote=True)
        ev_title_esc = html.escape(ev["title"], quote=True)
        markers_svg.append(
            f'<g class="ev-marker" data-event-id="{ev_id_esc}" tabindex="0" '
            f'role="button" aria-label="{ev_title_esc}">'
            f'<circle cx="{cx}" cy="{cy}" r="6" class="ev-dot" />'
            f'<circle cx="{cx}" cy="{cy}" r="11" class="ev-hit" />'
            f"</g>"
        )

    y_labels = [
        (pad_t + 4, f"{max_v:.2f}"),
        (pad_t + plot_h / 2 + 4, f"{(max_v + min_v) / 2:.2f}"),
        (pad_t + plot_h + 4, f"{min_v:.2f}"),
    ]
    grid_lines = "".join(
        f'<line x1="{pad_l}" y1="{y - 4:.1f}" x2="{width - pad_r}" y2="{y - 4:.1f}" '
        f'class="grid-line" />'
        f'<text x="{pad_l - 8}" y="{y:.1f}" text-anchor="end" class="axis-label">'
        f"{html.escape(lbl)}</text>"
        for y, lbl in y_labels
    )

    first_lbl = html.escape(series[0]["date"]) if series else ""
    last_lbl = html.escape(series[-1]["date"]) if series else ""
    x_labels = (
        f'<text x="{pad_l}" y="{height - 10}" text-anchor="start" class="axis-label">'
        f"{first_lbl}</text>"
        f'<text x="{width - pad_r}" y="{height - 10}" text-anchor="end" class="axis-label">'
        f"{last_lbl}</text>"
    )

    return (
        f'<svg viewBox="0 0 {width} {height}" class="curve-svg" role="img" '
        f'aria-label="价格/净值与关键事件曲线">'
        f"{grid_lines}"
        f'<polygon points="{area_pts}" class="curve-area" />'
        f'<polyline points="{polyline_pts}" class="curve-line" />'
        f"{''.join(markers_svg)}"
        f"{x_labels}"
        f"</svg>"
    )


def generate_interactive_dashboard(
    workspace_snapshot: dict[str, Any],
    *,
    title: str,
    price_series: list[dict[str, Any]] | None = None,
    events: list[dict[str, Any]] | None = None,
    metrics: list[dict[str, Any]] | None = None,
    citations: list[dict[str, Any]] | None = None,
    theme: str = "light",
) -> dict[str, Any]:
    """Compile a deterministic, self-contained interactive HTML dashboard artifact."""
    safe_theme = "dark" if str(theme).strip().lower() == "dark" else "light"
    clean_title = (
        title.strip() if isinstance(title, str) and title.strip() else "Vibe 交互式投研仪表盘"
    )
    ws = workspace_snapshot if isinstance(workspace_snapshot, dict) else {}
    symbol = str(ws.get("symbol") or "").strip().upper()
    kind = str(ws.get("kind") or "company").strip()
    thesis = str(ws.get("thesis_statement") or "尚未填写核心投研论点。").strip()
    invalidation = str(ws.get("invalidation_criteria") or "尚未设定论点失效红线。").strip()
    conviction = int(ws.get("conviction_score") or 50)

    norm_series = _normalize_price_series(price_series, conviction)
    norm_events = _normalize_events(events, norm_series)
    norm_metrics = _normalize_metrics(metrics, ws)
    norm_citations = _normalize_citations(citations, ws)

    categories: list[str] = ["全部"]
    for m in norm_metrics:
        cat = m["category"]
        if cat and cat not in categories:
            categories.append(cat)

    payload = {
        "title": clean_title,
        "symbol": symbol,
        "kind": kind,
        "theme": safe_theme,
        "conviction_score": conviction,
        "price_series": norm_series,
        "events": norm_events,
        "metrics": norm_metrics,
        "citations": norm_citations,
    }
    json_script = _safe_json_for_script(payload)
    svg_markup = _build_svg_chart(norm_series, norm_events)

    filter_buttons_html = "".join(
        f'<button type="button" class="filter-btn{" is-active" if idx == 0 else ""}" '
        f'data-cat="{html.escape(cat, quote=True)}">{html.escape(cat)}</button>'
        for idx, cat in enumerate(categories)
    )

    metrics_rows_html = "".join(
        f'<div class="metric-card" data-category="{html.escape(m["category"], quote=True)}" '
        f'data-search="{html.escape((m["label"] + " " + m["note"]).lower(), quote=True)}">'
        f'<div class="metric-cat">{html.escape(m["category"])}</div>'
        f'<div class="metric-label">{html.escape(m["label"])}</div>'
        f'<div class="metric-val">{html.escape(m["value"])}</div>'
        f'<div class="metric-note">{html.escape(m["note"])}</div>'
        f"</div>"
        for m in norm_metrics
    )

    citations_list_html = "".join(
        f'<button type="button" class="cite-row{" is-active" if idx == 0 else ""}" '
        f'data-cite-id="{html.escape(c["id"], quote=True)}">'
        f'<span class="cite-id">{html.escape(c["id"])}</span>'
        f'<span class="cite-source">{html.escape(c["source"])}</span>'
        f'<span class="cite-date">{html.escape(c["as_of"])}</span>'
        f"</button>"
        for idx, c in enumerate(norm_citations)
    )

    first_event = norm_events[0]
    first_cite = norm_citations[0]
    esc_title = html.escape(clean_title, quote=True)
    esc_symbol = html.escape(symbol or "MULTI-ASSET", quote=True)
    esc_kind = html.escape(kind, quote=True)
    esc_thesis = html.escape(thesis, quote=True)
    esc_invalidation = html.escape(invalidation, quote=True)

    html_doc = f"""<!doctype html>
<html lang="zh-CN" data-theme="{safe_theme}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{esc_title}</title>
<style>
:root {{
  --bg: #fafaf9;
  --surface: #ffffff;
  --ink: #18181b;
  --muted: #63636e;
  --line: #e4e4e7;
  --border-strong: #18181b;
  --amber: #d97706;
  --amber-soft: #fef3c7;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif;
}}
:root[data-theme="dark"] {{
  --bg: #111114;
  --surface: #18181c;
  --ink: #f4f4f5;
  --muted: #a1a1aa;
  --line: #27272f;
  --border-strong: #f4f4f5;
  --amber: #f59e0b;
  --amber-soft: #3a2a12;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  padding: 20px;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 13px;
  line-height: 1.55;
  font-variant-numeric: tabular-nums;
}}
.shell {{
  max-width: 980px;
  margin: 0 auto;
  display: grid;
  gap: 16px;
}}
.masthead {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}}
.masthead h1 {{
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  letter-spacing: -0.02em;
}}
.meta-strip {{
  display: inline-flex;
  gap: 12px;
  font-size: 12px;
  color: var(--muted);
  font-family: var(--mono);
}}
.thesis-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}}
.panel {{
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px;
}}
.panel-kicker {{
  font-size: 11px;
  font-weight: 600;
  color: var(--muted);
  letter-spacing: 0.04em;
  margin-bottom: 6px;
}}
.panel-text {{
  margin: 0;
  color: var(--ink);
  white-space: pre-wrap;
}}
.amber-accent {{
  color: var(--amber);
  font-weight: 600;
}}
.chart-layout {{
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(220px, 1fr);
  gap: 14px;
  align-items: start;
}}
@media (max-width: 720px) {{
  .chart-layout {{ grid-template-columns: 1fr; }}
}}
.curve-svg {{
  width: 100%;
  height: auto;
  display: block;
}}
.grid-line {{ stroke: var(--line); stroke-width: 1; }}
.axis-label {{ fill: var(--muted); font-size: 10px; font-family: var(--mono); }}
.curve-line {{ fill: none; stroke: var(--ink); stroke-width: 2; }}
.curve-area {{ fill: var(--amber-soft); opacity: 0.45; }}
.ev-marker {{ cursor: pointer; }}
.ev-dot {{ fill: var(--amber); stroke: var(--surface); stroke-width: 2; }}
.ev-hit {{ fill: transparent; }}
.ev-marker.is-selected .ev-dot {{ fill: var(--ink); stroke: var(--amber); stroke-width: 2.5; }}
.inspector {{
  border-left: 2px solid var(--amber);
  padding-left: 12px;
  display: grid;
  gap: 6px;
}}
.inspector-title {{ font-size: 14px; font-weight: 600; }}
.inspector-meta {{ font-size: 11px; color: var(--muted); font-family: var(--mono); }}
.inspector-body {{ margin: 0; color: var(--ink); }}
.toolbar {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}}
.filter-bar {{
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
}}
.filter-btn {{
  background: transparent;
  color: var(--muted);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}}
.filter-btn.is-active {{
  color: var(--ink);
  border-color: var(--border-strong);
  font-weight: 600;
}}
.search-input {{
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 12px;
  min-width: 180px;
}}
.metrics-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 10px;
}}
.metric-card {{
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 10px 12px;
  display: grid;
  gap: 4px;
}}
.metric-card[hidden] {{ display: none; }}
.metric-cat {{ font-size: 11px; color: var(--amber); font-weight: 600; }}
.metric-label {{ font-size: 12px; color: var(--muted); }}
.metric-val {{ font-size: 18px; font-weight: 600; font-family: var(--mono); }}
.metric-note {{ font-size: 11px; color: var(--muted); }}
.cite-layout {{
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr);
  gap: 12px;
}}
@media (max-width: 720px) {{
  .cite-layout {{ grid-template-columns: 1fr; }}
}}
.cite-list {{ display: grid; gap: 6px; align-content: start; }}
.cite-row {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  width: 100%;
  text-align: left;
  background: transparent;
  color: var(--ink);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 8px 10px;
  font-size: 12px;
  cursor: pointer;
}}
.cite-row.is-active {{ border-color: var(--border-strong); font-weight: 600; }}
.cite-id {{ font-family: var(--mono); color: var(--amber); }}
.cite-source {{ flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.cite-date {{ font-family: var(--mono); font-size: 11px; color: var(--muted); }}
.cite-detail {{
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 12px;
  background: var(--bg);
}}
</style>
</head>
<body>
<main class="shell">
  <header class="masthead">
    <h1>{esc_title}</h1>
    <div class="meta-strip">
      <span>{esc_symbol}</span>
      <span>{esc_kind}</span>
      <span class="amber-accent">置信度 {conviction}/100</span>
    </div>
  </header>

  <section class="thesis-grid" aria-label="论点与失效红线">
    <article class="panel">
      <div class="panel-kicker">核心投研论点</div>
      <p class="panel-text">{esc_thesis}</p>
    </article>
    <article class="panel">
      <div class="panel-kicker">论点失效红线</div>
      <p class="panel-text">{esc_invalidation}</p>
    </article>
  </section>

  <section class="panel" aria-label="交互价格与事件检查器">
    <div class="panel-kicker">价格 / 净值曲线与事件节点（点击琥珀色圆点查看详情）</div>
    <div class="chart-layout">
      <div>{svg_markup}</div>
      <aside class="inspector" aria-live="polite">
        <div class="inspector-meta" id="ev-meta">{html.escape(first_event["date"])} · {html.escape(first_event["impact"])}</div>
        <div class="inspector-title" id="ev-title">{html.escape(first_event["title"])}</div>
        <p class="inspector-body" id="ev-detail">{html.escape(first_event["detail"])}</p>
      </aside>
    </div>
  </section>

  <section class="panel" aria-label="关键指标筛选">
    <div class="toolbar">
      <div class="filter-bar" id="metric-filters">{filter_buttons_html}</div>
      <input id="metric-search" class="search-input" type="search" placeholder="筛选指标名称或备注…" aria-label="筛选指标" />
    </div>
    <div class="metrics-grid" id="metrics-grid">{metrics_rows_html}</div>
  </section>

  <section class="panel" aria-label="引证与子代理证据">
    <div class="panel-kicker">证据引证检视器</div>
    <div class="cite-layout">
      <div class="cite-list" id="cite-list">{citations_list_html}</div>
      <div class="cite-detail" aria-live="polite">
        <div class="inspector-meta" id="cite-meta">{html.escape(first_cite["id"])} · {html.escape(first_cite["as_of"])}</div>
        <div class="inspector-title" id="cite-source">{html.escape(first_cite["source"])}</div>
        <p class="inspector-body" id="cite-excerpt">{html.escape(first_cite["excerpt"])}</p>
      </div>
    </div>
  </section>
</main>
<script id="vibe-dashboard-data" type="application/json">{json_script}</script>
<script>
(function () {{
  "use strict";
  var dataEl = document.getElementById("vibe-dashboard-data");
  if (!dataEl) return;
  var payload = JSON.parse(dataEl.textContent || "{{}}");
  var eventsById = Object.create(null);
  (payload.events || []).forEach(function (ev) {{ eventsById[ev.id] = ev; }});
  var citesById = Object.create(null);
  (payload.citations || []).forEach(function (c) {{ citesById[c.id] = c; }});

  var evMeta = document.getElementById("ev-meta");
  var evTitle = document.getElementById("ev-title");
  var evDetail = document.getElementById("ev-detail");
  var markers = Array.prototype.slice.call(document.querySelectorAll(".ev-marker"));

  function selectEvent(evId) {{
    var ev = eventsById[evId];
    if (!ev) return;
    markers.forEach(function (node) {{
      node.classList.toggle("is-selected", node.getAttribute("data-event-id") === evId);
    }});
    if (evMeta) evMeta.textContent = (ev.date || "") + " · " + (ev.impact || "");
    if (evTitle) evTitle.textContent = ev.title || "";
    if (evDetail) evDetail.textContent = ev.detail || "";
  }}

  markers.forEach(function (node) {{
    node.addEventListener("click", function () {{
      selectEvent(node.getAttribute("data-event-id"));
    }});
    node.addEventListener("keydown", function (evt) {{
      if (evt.key === "Enter" || evt.key === " ") {{
        evt.preventDefault();
        selectEvent(node.getAttribute("data-event-id"));
      }}
    }});
  }});
  if (markers.length > 0) {{
    selectEvent(markers[0].getAttribute("data-event-id"));
  }}

  var activeCat = "全部";
  var filterBtns = Array.prototype.slice.call(document.querySelectorAll(".filter-btn"));
  var metricCards = Array.prototype.slice.call(document.querySelectorAll(".metric-card"));
  var searchInput = document.getElementById("metric-search");

  function applyMetricFilter() {{
    var q = (searchInput && searchInput.value ? searchInput.value : "").trim().toLowerCase();
    metricCards.forEach(function (card) {{
      var cat = card.getAttribute("data-category") || "";
      var hay = card.getAttribute("data-search") || "";
      var catOk = activeCat === "全部" || cat === activeCat;
      var qOk = !q || hay.indexOf(q) !== -1;
      card.hidden = !(catOk && qOk);
    }});
  }}

  filterBtns.forEach(function (btn) {{
    btn.addEventListener("click", function () {{
      activeCat = btn.getAttribute("data-cat") || "全部";
      filterBtns.forEach(function (b) {{
        b.classList.toggle("is-active", b === btn);
      }});
      applyMetricFilter();
    }});
  }});
  if (searchInput) {{
    searchInput.addEventListener("input", applyMetricFilter);
  }}

  var citeRows = Array.prototype.slice.call(document.querySelectorAll(".cite-row"));
  var citeMeta = document.getElementById("cite-meta");
  var citeSource = document.getElementById("cite-source");
  var citeExcerpt = document.getElementById("cite-excerpt");

  function selectCitation(cid) {{
    var item = citesById[cid];
    if (!item) return;
    citeRows.forEach(function (row) {{
      row.classList.toggle("is-active", row.getAttribute("data-cite-id") === cid);
    }});
    if (citeMeta) citeMeta.textContent = (item.id || "") + " · " + (item.as_of || "");
    if (citeSource) citeSource.textContent = item.source || "";
    if (citeExcerpt) citeExcerpt.textContent = item.excerpt || "";
  }}

  citeRows.forEach(function (row) {{
    row.addEventListener("click", function () {{
      selectCitation(row.getAttribute("data-cite-id"));
    }});
  }});
}})();
</script>
</body>
</html>
"""

    digest = hashlib.sha256(html_doc.encode("utf-8")).hexdigest()
    slug = _slugify(symbol or clean_title)
    artifact_id = f"dash-{digest[:12]}"
    filename = f"report-{slug}-{digest[:8]}.html"
    summary = (
        f"交互式仪表盘《{clean_title}》（{len(norm_series)} 个序列点、"
        f"{len(norm_events)} 个事件节点、{len(norm_metrics)} 项指标、"
        f"{len(norm_citations)} 条引证）"
    )
    log.info(
        "vibe_html_dashboard_compiled artifact_id=%s bytes=%d theme=%s",
        artifact_id,
        len(html_doc.encode("utf-8")),
        safe_theme,
    )
    return {
        "artifact_id": artifact_id,
        "filename": filename,
        "sha256": digest,
        "html": html_doc,
        "csp_sandbox": "allow-scripts",
        "summary": summary,
    }
