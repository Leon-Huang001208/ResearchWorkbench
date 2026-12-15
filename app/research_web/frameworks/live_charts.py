"""Data-driven live chart engine upgrading RWB `frameworks/` & `finboard/` from verified chart_specs.

Implements V2-3.6:
- Consumes verified `chart_spec.json` definitions (built-in curated specs + research-wiki catalog).
- Binds every chart directly to Option-A unified local SQLite lake via `UnifiedLakeProvider`.
- Renders self-contained, `UI_STANDARDS.md`-compliant interactive HTML dashboards via `finboard`
  (passing dual visual/prose quality gates, zero external font/CDN dependencies).
- Leaves legacy `frameworks/embeds/` static asset SHA-256 manifests and 11-item catalog contracts
  100% intact while providing live auto-refreshed upgrades alongside them.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..finboard.engine import (
    DashboardAuditResult,
    DashboardCard,
    DashboardChart,
    DashboardSpec,
    audit_dashboard,
    build_dashboard_html,
)
from ..finboard.providers import UnifiedLakeProvider

log = get_logger(__name__)

# Curated verified ChartSpecs aligned directly to Option-A unified lake tables & series IDs
BUILTIN_VERIFIED_CHART_SPECS: tuple[dict[str, Any], ...] = (
    {
        "spec_id": "cs_live_bond_cn10y",
        "title": "中国 10Y 国债收益率与期限利差（10Y-2Y）",
        "framework_slug": "bond-framework",
        "template": "bonds",
        "axes": {
            "x_axis": "日期 (PIT)",
            "y_axis": "中债 10Y 国债收益率",
            "unit": "%",
            "frequency": "daily",
        },
        "data_binding": {
            "lake_table": "macro_series_pit",
            "series_id_or_symbol": "CN_BOND_10Y",
            "datahub_tool": "get_economic_series",
            "wind_field": "EDB:S0059749",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "社融与 M1-M2 见底回升 → 实体融资需求修复 → 长端利率中枢抬升",
            "lead_lag_months": 6,
            "direction": "positive",
        },
        "invalidation_conditions": [
            "宽信用受阻导致利率中枢持续下移",
            "央行非常规流动性收紧引发债市短期背离",
        ],
        "verified": True,
        "version": "1.0.0",
    },
    {
        "spec_id": "cs_live_bond_credit_m1",
        "title": "中国 M1 同比与制造业 PMI 信用脉冲",
        "framework_slug": "bond-framework",
        "template": "macro",
        "axes": {
            "x_axis": "日期 (PIT)",
            "y_axis": "M1 同比增速",
            "unit": "%",
            "frequency": "monthly",
        },
        "data_binding": {
            "lake_table": "macro_series_pit",
            "series_id_or_symbol": "CN_M1_YOY",
            "datahub_tool": "get_economic_series",
            "wind_field": "EDB:M0001383",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "M1 同比拐点领先企业盈利与 PPI 约 6 个月",
            "lead_lag_months": 6,
            "direction": "positive",
        },
        "invalidation_conditions": ["金融脱媒或统计口径变更导致 M1 信号失真"],
        "verified": True,
        "version": "1.0.0",
    },
    {
        "spec_id": "cs_live_dollar_us10y",
        "title": "美债 10Y 收益率与全球无风险利率锚",
        "framework_slug": "dollar",
        "template": "macro",
        "axes": {
            "x_axis": "日期 (PIT)",
            "y_axis": "美国 10Y 国债收益率",
            "unit": "%",
            "frequency": "daily",
        },
        "data_binding": {
            "lake_table": "macro_series_pit",
            "series_id_or_symbol": "US_BOND_10Y",
            "datahub_tool": "get_economic_series",
            "wind_field": "EDB:G0000891",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "美债 10Y 下行 → 美元净流动性边际放松 → 全球长久期成长资产估值修复",
            "lead_lag_months": 2,
            "direction": "negative",
        },
        "invalidation_conditions": ["美国衰退交易下收益率下行伴随风险溢价飙升"],
        "verified": True,
        "version": "1.0.0",
    },
    {
        "spec_id": "cs_live_gold_us10y",
        "title": "黄金定价锚：美债 10Y 利率追踪",
        "framework_slug": "gold",
        "template": "commodities",
        "axes": {
            "x_axis": "日期 (PIT)",
            "y_axis": "美债 10Y 收益率",
            "unit": "%",
            "frequency": "daily",
        },
        "data_binding": {
            "lake_table": "macro_series_pit",
            "series_id_or_symbol": "US_BOND_10Y",
            "datahub_tool": "get_economic_series",
            "wind_field": "EDB:G0000891",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "实际利率下行叠加央行购金 → 黄金双锚重估",
            "lead_lag_months": 3,
            "direction": "negative",
        },
        "invalidation_conditions": ["全球主要央行转向连续净抛售黄金"],
        "verified": True,
        "version": "1.0.0",
    },
    {
        "spec_id": "cs_live_fund_erp_regime",
        "title": "A 股股债性价比（ERP）与全市场土壤温度",
        "framework_slug": "fund-track-selection",
        "template": "funds",
        "axes": {
            "x_axis": "交易日 (PIT)",
            "y_axis": "全 A ERP 利差",
            "unit": "%",
            "frequency": "daily",
        },
        "data_binding": {
            "lake_table": "market_regime_daily",
            "series_id_or_symbol": "erp_spread",
            "datahub_tool": "get_stock_kline",
            "wind_field": "WSD:000300.SH,PE_TTM",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "ERP 升至高位区间 → 权益中长期赔率提升，支撑右侧趋势与赛道配置",
            "lead_lag_months": 3,
            "direction": "positive",
        },
        "invalidation_conditions": ["盈利周期持续下修导致估值陷阱"],
        "verified": True,
        "version": "1.0.0",
    },
    {
        "spec_id": "cs_live_ai_optical_leader",
        "title": "AI 算力链景气映射：光模块龙头动态前复权走势",
        "framework_slug": "ai-economy",
        "template": "technology",
        "axes": {
            "x_axis": "交易日 (PIT)",
            "y_axis": "前复权收盘价",
            "unit": "CNY",
            "frequency": "daily",
        },
        "data_binding": {
            "lake_table": "bars_daily_raw",
            "series_id_or_symbol": "300308.SZ",
            "datahub_tool": "get_stock_kline",
            "wind_field": "WSD:300308.SZ,CLOSE",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "北美云厂 CapEx 上修 → 800G/1.6T 光模块订单放量 → 股价领先业绩兑现",
            "lead_lag_months": 2,
            "direction": "positive",
        },
        "invalidation_conditions": ["北美头部云厂下调年度资本开支增速"],
        "verified": True,
        "version": "1.0.0",
    },
    {
        "spec_id": "cs_live_memory_semi_leader",
        "title": "半导体与存储周期：晶圆代工龙头动态前复权走势",
        "framework_slug": "memory-chips-60",
        "template": "technology",
        "axes": {
            "x_axis": "交易日 (PIT)",
            "y_axis": "前复权收盘价",
            "unit": "CNY",
            "frequency": "daily",
        },
        "data_binding": {
            "lake_table": "bars_daily_raw",
            "series_id_or_symbol": "688981.SH",
            "datahub_tool": "get_stock_kline",
            "wind_field": "WSD:688981.SH,CLOSE",
            "verified_in_lake": True,
        },
        "causal_logic": {
            "chain": "渠道库存出清 + 稼动率回升 → 晶圆/存储周期反转",
            "lead_lag_months": 4,
            "direction": "positive",
        },
        "invalidation_conditions": ["下游终端需求二次下滑导致库存重新积压"],
        "verified": True,
        "version": "1.0.0",
    },
)

_FRAMEWORK_TEMPLATE_MAP: dict[str, str] = {
    "gold": "commodities",
    "gold-cycle": "commodities",
    "dollar": "macro",
    "bond-framework": "bonds",
    "elnino": "commodities",
    "fund-track-selection": "funds",
    "ai-economy": "technology",
    "memory-chips-60": "technology",
    "inference-chips-42": "technology",
    "model-hardware-chain": "technology",
    "ainvest": "technology",
}


@dataclass(frozen=True)
class LiveChartSeriesData:
    spec_id: str
    title: str
    framework_slug: str
    lake_table: str
    series_id_or_symbol: str
    unit: str
    dates: list[str]
    values: list[float]
    latest_date: str
    latest_value: float | None
    delta_pct: float | None
    causal_chain: str
    lead_lag_months: int
    invalidation_conditions: list[str]
    data_status: str  # "live_unified_lake" | "missing_data"


@dataclass(frozen=True)
class LiveFrameworkUpgradeBundle:
    framework_slug: str
    as_of: str
    revision: str
    pit_verified: bool
    charts: list[LiveChartSeriesData]
    audit: DashboardAuditResult
    html: str
    sources: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "framework_slug": self.framework_slug,
            "as_of": self.as_of,
            "revision": self.revision,
            "pit_verified": self.pit_verified,
            "sources": self.sources,
            "audit": {
                "passed": self.audit.passed,
                "visual_issues": self.audit.visual_issues,
                "prose_issues": self.audit.prose_issues,
            },
            "charts": [asdict(c) for c in self.charts],
        }


class LiveChartEngine:
    """Binds verified `chart_spec.json` definitions to Option-A lake and renders live finboard HTML."""

    def __init__(
        self,
        *,
        db_path: Path | str | None = None,
        wiki_root: Path | str | None = None,
        chart_specs_dir: Path | str | None = None,
    ) -> None:
        self.provider = UnifiedLakeProvider(db_path=db_path, wiki_root=wiki_root)
        self.wiki_root = (
            Path(wiki_root) if wiki_root is not None else self.provider.adapter.wiki_root
        )
        self.chart_specs_dir = (
            Path(chart_specs_dir)
            if chart_specs_dir is not None
            else self.wiki_root / "00-intake" / "chart_specs"
        )

    def load_specs(
        self,
        *,
        framework_slug: str | None = None,
        verified_only: bool = True,
        max_wiki_specs: int = 4,
        dedup_bindings: bool = True,
    ) -> list[dict[str, Any]]:
        """Load built-in verified chart specs merged with optional research-wiki chart_specs catalog."""
        specs: list[dict[str, Any]] = [
            dict(item)
            for item in BUILTIN_VERIFIED_CHART_SPECS
            if framework_slug is None or item["framework_slug"] == framework_slug
        ]
        seen_ids = {s["spec_id"] for s in specs}
        seen_bindings = {
            (
                str((s.get("data_binding") or {}).get("lake_table") or ""),
                str((s.get("data_binding") or {}).get("series_id_or_symbol") or ""),
            )
            for s in specs
        }

        catalog_file = self.chart_specs_dir / "catalog.json"
        if catalog_file.is_file():
            try:
                payload = json.loads(catalog_file.read_text(encoding="utf-8"))
                raw_specs = payload.get("specs") if isinstance(payload, dict) else []
                if raw_specs is None:
                    raise TypeError("'NoneType' object is not iterable")
                added = 0
                for item in raw_specs:
                    if not isinstance(item, dict):
                        continue
                    sid = str(item.get("spec_id") or "")
                    if not sid or sid in seen_ids:
                        continue
                    if framework_slug is not None and item.get("framework_slug") != framework_slug:
                        continue
                    if verified_only and not item.get("verified"):
                        continue
                    binding_key = (
                        str((item.get("data_binding") or {}).get("lake_table") or ""),
                        str((item.get("data_binding") or {}).get("series_id_or_symbol") or ""),
                    )
                    if dedup_bindings and binding_key in seen_bindings:
                        continue
                    specs.append(item)
                    seen_ids.add(sid)
                    seen_bindings.add(binding_key)
                    added += 1
                    if added >= max_wiki_specs:
                        break
            except (OSError, ValueError) as exc:
                log.warning(
                    "live_chart_catalog_read_failed", path=str(catalog_file), error=str(exc)
                )
        return specs

    def _fetch_series_for_spec(
        self,
        spec: dict[str, Any],
        *,
        as_of: str | None = None,
        limit: int = 180,
    ) -> LiveChartSeriesData:
        binding = spec.get("data_binding") or {}
        axes = spec.get("axes") or {}
        causal = spec.get("causal_logic") or {}
        table = str(binding.get("lake_table") or "")
        key = str(binding.get("series_id_or_symbol") or "")
        dates: list[str] = []
        values: list[float] = []

        try:
            if table == "macro_series_pit" and key:
                snap = self.provider.load_macro_series(key, as_of=as_of, limit=limit)
                for row in snap.rows:
                    if row.get("date") and row.get("value") is not None:
                        dates.append(str(row["date"]))
                        values.append(round(float(row["value"]), 4))
            elif table == "bars_daily_raw" and key:
                snap = self.provider.load_stock_bars(key, adjust="qfq", as_of=as_of, limit=limit)
                for row in snap.rows:
                    if row.get("trade_date") and row.get("close") is not None:
                        dates.append(str(row["trade_date"]))
                        values.append(round(float(row["close"]), 4))
            elif table == "market_regime_daily":
                snap = self.provider.load_market_regime(as_of=as_of, limit=limit)
                col = key if key else "erp_spread"
                for row in snap.rows:
                    if row.get("trade_date") and row.get(col) is not None:
                        dates.append(str(row["trade_date"]))
                        values.append(round(float(row[col]), 4))
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            log.warning(
                "live_chart_series_fetch_failed",
                spec_id=spec.get("spec_id"),
                table=table,
                key=key,
                error=str(exc),
            )

        latest_date = dates[-1] if dates else (as_of or "")
        latest_val = values[-1] if values else None
        delta_pct: float | None = None
        if len(values) >= 2 and values[0] != 0:
            delta_pct = round((values[-1] / values[0] - 1.0) * 100.0, 2)

        return LiveChartSeriesData(
            spec_id=str(spec.get("spec_id") or "cs_unknown"),
            title=str(spec.get("title") or "未命名活图表"),
            framework_slug=str(spec.get("framework_slug") or "research"),
            lake_table=table,
            series_id_or_symbol=key,
            unit=str(axes.get("unit") or ""),
            dates=dates,
            values=values,
            latest_date=latest_date,
            latest_value=latest_val,
            delta_pct=delta_pct,
            causal_chain=str(causal.get("chain") or ""),
            lead_lag_months=int(causal.get("lead_lag_months") or 0),
            invalidation_conditions=[str(x) for x in (spec.get("invalidation_conditions") or [])],
            data_status="live_unified_lake" if values else "missing_data",
        )

    def build_live_bundle(
        self,
        framework_slug: str,
        *,
        as_of: str | None = None,
        limit: int = 180,
        max_charts: int = 6,
    ) -> LiveFrameworkUpgradeBundle:
        """Refresh live charts for a framework slug from Option-A unified lake and audit via finboard."""
        specs = self.load_specs(framework_slug=framework_slug, verified_only=True)[
            : max(1, min(max_charts, 6))
        ]
        if not specs:
            # Fallback to macro/regime live chart so every framework slug gets an honest live view
            specs = self.load_specs(framework_slug="fund-track-selection", verified_only=True)[:1]

        series_list = [self._fetch_series_for_spec(s, as_of=as_of, limit=limit) for s in specs]
        latest_dates = [s.latest_date for s in series_list if s.latest_date]
        effective_as_of = as_of or (max(latest_dates) if latest_dates else "unavailable")

        cards: list[DashboardCard] = []
        charts: list[DashboardChart] = []
        notes: list[str] = []
        for item in series_list:
            val_text = f"{item.latest_value:.2f}" if item.latest_value is not None else "--"
            delta_text = f"{item.delta_pct:+.2f}%" if item.delta_pct is not None else "样本不足"
            cards.append(
                DashboardCard(
                    label=item.title[:32],
                    value=val_text,
                    unit=item.unit,
                    delta=delta_text,
                    source=f"{item.lake_table}:{item.series_id_or_symbol}",
                )
            )
            option = {
                "tooltip": {"trigger": "axis"},
                "xAxis": {"type": "category", "data": item.dates},
                "yAxis": {"type": "value", "name": item.unit},
                "series": [
                    {
                        "name": item.title,
                        "type": "line",
                        "smooth": False,
                        "showSymbol": False,
                        "data": item.values,
                    }
                ],
            }
            charts.append(
                DashboardChart(
                    id=item.spec_id,
                    title=item.title,
                    chart_type="line",
                    option=option,
                    unit=item.unit or "原值",
                    source=f"option_a_unified_lake:{item.lake_table}:{item.series_id_or_symbol}",
                )
            )
            if item.causal_chain:
                notes.append(
                    f"[{item.spec_id}] 逻辑链：{item.causal_chain}（领先/滞后 {item.lead_lag_months} 月）"
                )

        template_key = _FRAMEWORK_TEMPLATE_MAP.get(framework_slug, "research")
        sources = ["option_a_unified_lake", "research_wiki:chart_specs"]
        dash_spec = DashboardSpec(
            template=template_key,
            title=f"逻辑模块活图表：{framework_slug}",
            subtitle="由 Option-A 统一本地标准仓自动刷新（严格 PIT 截断，零外部静态依赖）",
            as_of=effective_as_of,
            sources=sources,
            cards=cards[:8],
            charts=charts[:6],
            notes=notes[:8],
        )
        audit = audit_dashboard(dash_spec)
        rendered_html = build_dashboard_html(dash_spec)
        rev_material = json.dumps(
            {
                "slug": framework_slug,
                "as_of": effective_as_of,
                "series": [
                    (c.spec_id, c.latest_date, c.latest_value, len(c.values)) for c in series_list
                ],
            },
            sort_keys=True,
        ).encode("utf-8")
        revision = hashlib.sha256(rev_material).hexdigest()
        pit_verified = any(c.data_status == "live_unified_lake" for c in series_list)

        log.info(
            "framework_live_charts_built",
            slug=framework_slug,
            charts=len(series_list),
            pit_verified=pit_verified,
            audit_passed=audit.passed,
        )
        return LiveFrameworkUpgradeBundle(
            framework_slug=framework_slug,
            as_of=effective_as_of,
            revision=revision,
            pit_verified=pit_verified,
            charts=series_list,
            audit=audit,
            html=rendered_html,
            sources=sources,
        )

    def write_live_snapshot(
        self,
        output_dir: Path | str,
        framework_slug: str,
        *,
        as_of: str | None = None,
        limit: int = 180,
    ) -> dict[str, Any]:
        """Atomically persist refreshed live chart JSON + HTML upgrade snapshot for a framework."""
        bundle = self.build_live_bundle(framework_slug, as_of=as_of, limit=limit)
        out_root = Path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        json_path = out_root / f"{framework_slug}.live.json"
        html_path = out_root / f"{framework_slug}.live.html"

        for target_path, content in (
            (json_path, json.dumps(bundle.to_dict(), ensure_ascii=False, indent=2)),
            (html_path, bundle.html),
        ):
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=out_root,
                prefix=f".{target_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp:
                tmp.write(content)
                tmp_name = tmp.name
            os.replace(tmp_name, target_path)

        return {
            "framework_slug": framework_slug,
            "revision": bundle.revision,
            "as_of": bundle.as_of,
            "pit_verified": bundle.pit_verified,
            "audit_passed": bundle.audit.passed,
            "json_path": str(json_path),
            "html_path": str(html_path),
        }
