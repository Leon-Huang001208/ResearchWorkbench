"""Discover exact built-in metric versions and check score component bindings."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.observability import get_logger
from core.roe_history import ROE_TTM_DEFINITION

from .analytics_drawdown import MAX_DRAWDOWN

if TYPE_CHECKING:
    from .analytics_scores import Component

log = get_logger(__name__)


@dataclass(frozen=True)
class MetricDefinition:
    metric_id: str
    version: str
    name: str
    category: str
    subjects: tuple[str, ...]
    scenarios: tuple[str, ...]
    unit: str
    inputs: tuple[str, ...]
    formula: str
    window: str
    limitations: str

    def require_binding(self, component: "Component") -> None:
        """Check identity and units before a caller uses this metric in a score."""
        actual = (component.metric_id, component.metric_version, component.unit)
        if actual != (self.metric_id, self.version, self.unit):
            log.warning("analytics_component_binding_mismatch")
            raise ValueError("metric_binding_mismatch")


_ROE_ID, _ROE_VERSION = ROE_TTM_DEFINITION.rsplit(".", 1)
_BUILTINS = (
    MetricDefinition(
        metric_id=MAX_DRAWDOWN.metric_id,
        version=MAX_DRAWDOWN.version,
        name="最大回撤",
        category="risk",
        subjects=("portfolio", "fund", "strategy"),
        scenarios=("event_study", "report", "strategy"),
        unit=MAX_DRAWDOWN.unit,
        inputs=("navs", "initial_nav"),
        formula="取各期净值除以截至当期的最高净值再减一的最小值。无回撤时为零。",
        window="按时间顺序使用完整窗口。显式传入期前资本或以首期净值起算。",
        limitations="仅接受同口径的有限正净值。负向比率，未年化。缺失期间及历史可用性由调用方核实。",
    ),
    MetricDefinition(
        metric_id=_ROE_ID,
        version=_ROE_VERSION,
        name="滚动归母净资产收益率",
        category="profitability",
        subjects=("company",),
        scenarios=("report", "screening"),
        unit="ratio",
        inputs=("parent_net_profit_ytd", "parent_equity"),
        formula="过去四季归母净利润除以期初与期末归母权益的简单平均值。",
        window="年末使用全年累计利润，其他季末从连续五期年内累计额还原四季利润。两期权益相隔一年。",
        limitations="仅支持人民币。负权益、零均值或缺少必要修订时无结果。未对融资或回购做时间加权。",
    ),
)


def discover_metrics(
    *, category: str | None = None, subject: str | None = None, scenario: str | None = None
) -> tuple[MetricDefinition, ...]:
    """Combine filters by intersection. Discovery grants no historical eligibility."""
    return tuple(
        metric
        for metric in _BUILTINS
        if (category is None or category == metric.category)
        and (subject is None or subject in metric.subjects)
        and (scenario is None or scenario in metric.scenarios)
    )


def resolve_metric(metric_id: str, *, version: str) -> MetricDefinition:
    """Only an explicit registered version may resolve. Never infer a latest version."""
    for metric in _BUILTINS:
        if (metric.metric_id, metric.version) == (metric_id, version):
            return metric
    log.warning("analytics_metric_version_unknown")
    raise ValueError("metric_version_unknown")
