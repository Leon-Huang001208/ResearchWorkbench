"""Read-only, code-driven architecture & live dataflow topology inspector.

Introspects the live FastAPI route table, Python AST cross-module imports under
``app/research_web/``, mapped React workspaces under ``app/research_web/ui_frontend/src/``,
and safe in-process runtime state on ``request.app.state.research`` so the
Today Architecture Flow view reflects the actual codebase and live status
without hardcoded fiction or extra third-party dependencies.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute

from core.observability import get_logger

from .runtime_telemetry import SSE_HEARTBEAT_FRAME

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/operations", tags=["architecture-topology"])

_PACKAGE_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _PACKAGE_ROOT.parent.parent
_UI_SRC_ROOT = _PACKAGE_ROOT / "ui_frontend" / "src"


@dataclass(frozen=True)
class _StageSpec:
    id: str
    code: str
    title: str
    subtitle: str
    order: int


@dataclass(frozen=True)
class _DomainSpec:
    id: str
    stage: str
    title: str
    short_title: str
    icon: str
    href: str
    summary: str
    automation_mode: str  # "auto" | "hybrid" | "manual_gate"
    route_prefixes: tuple[str, ...]
    py_prefixes: tuple[str, ...]
    ui_files: tuple[str, ...]
    storage_targets: tuple[str, ...] = ()


STAGES: tuple[_StageSpec, ...] = (
    _StageSpec(
        "delivery_rsi",
        "L5",
        "交付与 RSI 演化层",
        "研报生产 · 成果外发 · 研究 RSI 闭环 · 系统观测",
        1,
    ),
    _StageSpec("apps", "L4", "投研业务应用层", "市场全景 · 资产 F9 · 实时情报 · 策略四席模拟", 2),
    _StageSpec(
        "intelligence",
        "L3",
        "AI 编排与逻辑认知层",
        "Logic OS · FinGPT 多底座编排 · 能力中心与 Specialist",
        3,
    ),
    _StageSpec(
        "compute_gate",
        "L2",
        "计算、治理与门控层",
        "DQ 质量门 · 排雷验证门 · 调度审批 · 工具级 DataHub RSI",
        4,
    ),
    _StageSpec(
        "data_foundation",
        "L1",
        "数据与存储底座层",
        "DataHub 多源中枢 · 本地 PIT 研究湖 · 知识库 · MCP 桥接",
        5,
    ),
)

DOMAIN_SPECS: tuple[_DomainSpec, ...] = (
    # L1 · 数据与存储底座层（最底层）
    _DomainSpec(
        id="datahub",
        stage="data_foundation",
        title="DataHub 多源中枢",
        short_title="DataHub",
        icon="database",
        href="#/settings/data",
        summary="统一接入 Wind、天软、国金、公开行情与财经源，提供冻结快照与权限目录。",
        automation_mode="auto",
        route_prefixes=("/api/research/data", "/api/research/datahub/execution"),
        py_prefixes=("datahub/", "event_datahub_bridge.py"),
        ui_files=(
            "datahub-center/DataHubCenterWorkspace.tsx",
            "datahub-center/MultiSourceComparePanel.tsx",
        ),
        storage_targets=("DataHub 快照缓存", "OS Keychain 凭据"),
    ),
    _DomainSpec(
        id="local_store",
        stage="data_foundation",
        title="本地 PIT 研究湖",
        short_title="PIT 研究湖",
        icon="layers",
        href="#/settings/knowledge",
        summary="WorkDisk Option-A 统一标准研究仓，承载不复权日线、独立复权因子与时点财报读穿。",
        automation_mode="auto",
        route_prefixes=(
            "/api/research/data/local-store",
            "/api/research/local-store",
            "/api/research/pit",
        ),
        py_prefixes=("local_store/", "pit_lake.py"),
        ui_files=("settings/",),
        storage_targets=("WorkDisk PIT Parquet/SQLite",),
    ),
    _DomainSpec(
        id="knowledge",
        stage="data_foundation",
        title="知识库与研究 Wiki",
        short_title="知识库 / Wiki",
        icon="book",
        href="#/settings/knowledge",
        summary="WeKnora 研报知识库与 research-wiki 图谱索引，提供单轮授权检索与原文冻结。",
        automation_mode="hybrid",
        route_prefixes=("/api/research/knowledge",),
        py_prefixes=("knowledge_backend/", "llm_wiki/"),
        ui_files=("settings/",),
        storage_targets=("WeKnora", "WorkDisk research-wiki SQLite"),
    ),
    _DomainSpec(
        id="mcp_bridge",
        stage="data_foundation",
        title="MCP 与本机集成桥",
        short_title="MCP / 本机桥",
        icon="plug",
        href="#/settings/local",
        summary="外部 Harness MCP 入口、本机数据桥及 Office/浏览器受控集成能力。",
        automation_mode="hybrid",
        route_prefixes=(
            "/api/research/mcp",
            "/mcp",
            "/api/research/local-integrations",
            "/api/research/integrations",
        ),
        py_prefixes=(
            "mcp_facade/",
            "mcp_registry/",
            "mcp_runtime/",
            "local_integrations/",
            "integrations/",
        ),
        ui_files=("office-addin/",),
        storage_targets=("个人 Bearer PAT / 账号权限表",),
    ),
    # L2 · 计算、治理与门控层
    _DomainSpec(
        id="dq_governance",
        stage="compute_gate",
        title="数据治理与接入审批门",
        short_title="DQ 治理门",
        icon="shield",
        href="#/settings/data",
        summary="DataHub 源准入、质量防火墙与新数据源 Onboarding 审核门控。",
        automation_mode="manual_gate",
        route_prefixes=("/api/research/datahub/governance", "/api/research/datahub/onboarding"),
        py_prefixes=("datahub/governance_routes.py", "datahub/onboarding_routes.py"),
        ui_files=(
            "datahub-center/OnboardingWorkspacePanel.tsx",
            "datahub-center/DataHubTriageBanner.tsx",
        ),
        storage_targets=("DataHub 治理账本",),
    ),
    _DomainSpec(
        id="veto_validation",
        stage="compute_gate",
        title="排雷与策略验证引擎",
        short_title="排雷 / 验证引擎",
        icon="lock",
        href="#/simulation/journal",
        summary="五大硬红线 Veto Gate 一票否决、严格 OOS 门禁与策略组合定量检验。",
        automation_mode="hybrid",
        route_prefixes=("/api/research/strategy-validation", "/api/research/pit-cockpit/veto"),
        py_prefixes=("strategy_validation/", "quant_audit/"),
        ui_files=("StrategyJournalWorkspace.tsx",),
        storage_targets=("验证回执与 PIT 排雷视图",),
    ),
    _DomainSpec(
        id="automation_gate",
        stage="compute_gate",
        title="自动化调度与事件总线",
        short_title="调度 / 审批门",
        icon="calendarClock",
        href="#/settings/operations",
        summary="事件订阅（入库/分析/提醒）、Research Bot 定时触发、循环熔断与人工复核开关。",
        automation_mode="manual_gate",
        route_prefixes=(
            "/api/research/automations",
            "/api/research/automation-runs",
            "/api/research/research-bots",
            "/api/research/project-tasks",
        ),
        py_prefixes=(
            "automation/",
            "research_bots.py",
            "research_bot_models.py",
            "project_task_routes.py",
        ),
        ui_files=(
            "operations/ResearchBotPanels.tsx",
            "operations/ClawSchedulesPanels.tsx",
            "automation-events.ts",
        ),
        storage_targets=("Automation 调度与事件队列",),
    ),
    _DomainSpec(
        id="rsi_datahub",
        stage="compute_gate",
        title="工具级 DataHub RSI 引擎",
        short_title="工具级 RSI",
        icon="zap",
        href="#/settings/data",
        summary="监控 DataHub 工具摩擦率与报错，自动生成参数/路由修复提案，重放验证后低风险自动回写。",
        automation_mode="auto",
        route_prefixes=("/api/research/datahub/rsi",),
        py_prefixes=("datahub/rsi_routes.py", "datahub/rsi/"),
        ui_files=("datahub-center/RsiEvolutionPanel.tsx",),
        storage_targets=("DataHub RSI SQLite 演化库",),
    ),
    # L3 · AI 编排与逻辑认知层
    _DomainSpec(
        id="logic_os",
        stage="intelligence",
        title="Logic OS 逻辑底座",
        short_title="Logic OS",
        icon="network",
        href="#/frameworks",
        summary="投资主线、标的库、今日裁决、四源共识迁移雷达与主观/量化双向档案。",
        automation_mode="hybrid",
        route_prefixes=(
            "/api/research/logic",
            "/api/research/frameworks",
            "/api/research/dossiers",
        ),
        py_prefixes=("logic/", "frameworks/", "dossiers/", "dossier_signal_routes.py"),
        ui_files=(
            "LogicWorkspace.tsx",
            "LogicPulseView.tsx",
            "LogicRadarPanel.tsx",
            "LogicThemesView.tsx",
            "LogicEntitiesView.tsx",
        ),
        storage_targets=("账号 logic.sqlite3 (8 表)",),
    ),
    _DomainSpec(
        id="fingpt",
        stage="intelligence",
        title="FinGPT / Harness 编排",
        short_title="FinGPT 编排",
        icon="chat",
        href="#/fingpt?view=ask",
        summary="外置 Harness 多模型对话、深度研究、交错时间线、交叉复核与多底座协同。",
        automation_mode="hybrid",
        route_prefixes=(
            "/api/research/fingpt-harness",
            "/api/research/harness",
            "/api/research/sessions",
            "/api/research/claw",
        ),
        py_prefixes=(
            "fingpt_harness/",
            "harness_registry/",
            "claw_routes.py",
            "claw_projects.py",
            "service.py",
        ),
        ui_files=("FinGPTTerminal.tsx", "fingpt/", "HarnessBridgeWidget.tsx"),
        storage_targets=("账号会话 Store / 工作区产物",),
    ),
    _DomainSpec(
        id="capabilities",
        stage="intelligence",
        title="能力中心与 Specialist",
        short_title="能力 / Skill 路由",
        icon="grid",
        href="#/skills",
        summary="179 项原子 Skill、买方投委会 Specialist 路由矩阵、连接器与沙箱插件目录。",
        automation_mode="auto",
        route_prefixes=(
            "/api/research/capabilities",
            "/api/research/specialists",
            "/api/research/plugins",
        ),
        py_prefixes=(
            "capabilities/",
            "specialists/",
            "plugins/",
            "plugin_routes.py",
            "research_skills/",
        ),
        ui_files=("SkillsWorkspace.tsx", "skills/"),
        storage_targets=("不可变能力版本目录",),
    ),
    # L4 · 投研业务应用层
    _DomainSpec(
        id="market",
        stage="apps",
        title="市场全景与广度",
        short_title="市场全景",
        icon="globe",
        href="#/market",
        summary="三地指数、全市场排名、板块资金情绪与广度评分投影。",
        automation_mode="auto",
        route_prefixes=("/api/research/market",),
        py_prefixes=(
            "market_routes.py",
            "market_service.py",
            "market_indices.py",
            "market_scoring/",
        ),
        ui_files=("MarketWorkspace.tsx", "market-metrics.ts", "market-handoffs.ts"),
        storage_targets=("账号 market-cache",),
    ),
    _DomainSpec(
        id="assets",
        stage="apps",
        title="资产自选与 F9 共振",
        short_title="资产 F9 终端",
        icon="candles",
        href="#/assets",
        summary="多市场资产目录、自选终端、日/分/分时 K 线、筹码与 7 维 PIT 共振洞察。",
        automation_mode="auto",
        route_prefixes=("/api/research/assets", "/api/research/asset-"),
        py_prefixes=(
            "asset_routes.py",
            "asset_workspace.py",
            "asset_research.py",
            "asset_directory.py",
            "asset_global_directory.py",
            "asset_history.py",
            "asset_history_jobs.py",
            "asset_intraday.py",
            "asset_minute_k.py",
        ),
        ui_files=("AssetWorkspace.tsx", "StockResonancePanel.tsx", "StockValuation.tsx", "assets/"),
        storage_targets=("账号自选与历史快照",),
    ),
    _DomainSpec(
        id="intel",
        stage="apps",
        title="实时情报与财经日历",
        short_title="情报与日历",
        icon="radar",
        href="#/intel/discovery",
        summary="27 路快讯源、研报观点、产业图谱、财经日历与事件研究时间线。",
        automation_mode="auto",
        route_prefixes=(
            "/api/research/discovery",
            "/api/research/events",
            "/api/research/event-",
            "/api/research/ai-news",
            "/api/research/aihot",
            "/api/research/hot",
        ),
        py_prefixes=(
            "discovery/",
            "event_timeline/",
            "event_studies/",
            "calendar_sources.py",
            "calendar_insights.py",
            "research_insights.py",
            "ai_news_",
            "aihot_",
            "hot_",
        ),
        ui_files=(
            "IntelNewsWorkspace.tsx",
            "IntelResearchWorkspace.tsx",
            "IntelCalendarWorkspace.tsx",
            "intel/",
        ),
        storage_targets=("事件 SQLite / 证据归档",),
    ),
    _DomainSpec(
        id="strategy",
        stage="apps",
        title="策略四席与实证模拟",
        short_title="策略四席模拟",
        icon="flask",
        href="#/simulation/macro",
        summary="宏观配置、框架轮动、持仓风控、T-1 ETF 动态择时模拟与滚动归因分析。",
        automation_mode="hybrid",
        route_prefixes=(
            "/api/research/pit-cockpit",
            "/api/research/strategy-experiments",
            "/api/research/portfolio-decisions",
            "/api/research/analytics",
        ),
        py_prefixes=(
            "pit_cockpit_routes.py",
            "strategy_experiments.py",
            "portfolio_decisions/",
            "analytics_",
        ),
        ui_files=(
            "StrategyMacroWorkspace.tsx",
            "StrategyFrameworksWorkspace.tsx",
            "StrategyJournalWorkspace.tsx",
            "StrategyEtfSimWorkspace.tsx",
        ),
        storage_targets=("WorkDisk PIT 湖 (ro) / 策略实验库",),
    ),
    # L5 · 交付与 RSI 演化层（顶层）
    _DomainSpec(
        id="reports",
        stage="delivery_rsi",
        title="报告工作流工厂",
        short_title="报告工厂",
        icon="document",
        href="#/reports",
        summary="周期研报模板生产、草稿交接、可信渲染与质量审阅（awaiting_review / blocked_data）。",
        automation_mode="manual_gate",
        route_prefixes=(
            "/api/research/report-workflows",
            "/api/research/report-runs",
            "/api/research/report-projects",
            "/api/research/reports",
        ),
        py_prefixes=(
            "report_workflows/",
            "report_workflow_routes.py",
            "report_routes.py",
            "report_studio",
        ),
        ui_files=("ReportsWorkspace.tsx", "reports/"),
        storage_targets=("报告项目与冻结版本目录",),
    ),
    _DomainSpec(
        id="delivery",
        stage="delivery_rsi",
        title="成果中心与通知外发",
        short_title="成果外发",
        icon="send",
        href="#/delivery",
        summary="成果归档核验、更正追踪以及飞书/企微/钉钉/Webhook 签名外发通道。",
        automation_mode="hybrid",
        route_prefixes=("/api/research/delivery",),
        py_prefixes=("delivery_center.py", "delivery.py", "delivery_validation.py"),
        ui_files=("DeliveryCenter.tsx",),
        storage_targets=("交付记录与渠道加密存储",),
    ),
    _DomainSpec(
        id="rsi_research",
        stage="delivery_rsi",
        title="研究级 RSI 7 步闭环",
        short_title="研究级 RSI",
        icon="spark",
        href="#/fingpt?view=projects",
        summary="研报解读→数据核验→策略复现→独立复核→回测验证→模拟运行→持续改进（含总熔断开关）。",
        automation_mode="manual_gate",
        route_prefixes=(
            "/api/research/drafts",
            "/api/research/rsi",
            "/api/research/research-drafts",
        ),
        py_prefixes=("research_draft_routes.py", "research_rsi/"),
        ui_files=("ResearchRsi.tsx", "ResearchDrafts.tsx", "rsi-model.ts", "rsi/"),
        storage_targets=("研究草稿与 RSI 状态账本",),
    ),
    _DomainSpec(
        id="operations",
        stage="delivery_rsi",
        title="系统观测与架构自省",
        short_title="系统观测",
        icon="gauge",
        href="#/settings/operations",
        summary="服务健康、存储清理、文档生成与全局分层架构自省。",
        automation_mode="auto",
        route_prefixes=(
            "/api/research/operations",
            "/api/research/documentation",
            "/api/research/workbench",
            "/api/research/p3",
        ),
        py_prefixes=(
            "operations.py",
            "architecture_topology.py",
            "runtime_telemetry.py",
            "documentation.py",
            "workbench.py",
            "p3_platform/",
            "main.py",
        ),
        ui_files=(
            "operations/OperationsPanels.tsx",
            "TodayWorkspace.tsx",
            "ArchitectureFlowWorkspace.tsx",
        ),
        storage_targets=("运行日志与诊断投影",),
    ),
)

# Verified canonical dataflow & RSI closed-loop edges (supplemented by live AST code imports).
CANONICAL_EDGES: tuple[tuple[str, str, str, str], ...] = (
    # Ingest -> Sense
    ("datahub", "market", "dataflow", "实时指数与板块行情快照"),
    ("datahub", "assets", "dataflow", "多市场 K 线、快照与 F9 财务"),
    ("datahub", "intel", "dataflow", "快讯、财经日历与公告流"),
    ("local_store", "assets", "dataflow", "PIT 湖历史日线与复权读穿"),
    ("local_store", "strategy", "dataflow", "只读 PIT 湖回测与土壤状态"),
    ("knowledge", "logic_os", "dataflow", "research-wiki Era 逻辑与研报证据"),
    ("knowledge", "fingpt", "dataflow", "授权知识片段检索回调"),
    ("mcp_bridge", "datahub", "dataflow", "本机桥接与外部源请求转发"),
    ("mcp_bridge", "fingpt", "dataflow", "Harness MCP 工具直调"),
    # Sense -> Think
    ("market", "logic_os", "dataflow", "盘面异动与广度信号输入四源雷达"),
    ("assets", "logic_os", "dataflow", "F9 7 维共振与标的档案双向同步"),
    ("intel", "logic_os", "dataflow", "资讯与主张投料入逻辑拆解"),
    ("intel", "fingpt", "dataflow", "热点情报一键预填 FinGPT 追问"),
    ("capabilities", "fingpt", "dataflow", "179 项 Skill 与 Specialist 路由装配"),
    # Think -> Gate & Adjacent-layer L1->L2 connectivity (zero isolated islands)
    ("datahub", "dq_governance", "dataflow", "数据源准入与 DQ 质量检查"),
    ("local_store", "veto_validation", "dataflow", "PIT 时点序列支撑排雷与 OOS 审计"),
    ("local_store", "dq_governance", "dataflow", "研究仓字段字典与写入合规校验"),
    ("local_store", "knowledge", "dataflow", "WorkDisk 研究仓与 Wiki 图谱双向索引"),
    ("knowledge", "dq_governance", "dataflow", "研报语料来源准入与原文归档核验"),
    ("mcp_bridge", "rsi_datahub", "dataflow", "外部 MCP 工具摩擦事件与容错采样"),
    ("mcp_bridge", "automation_gate", "dataflow", "本机桥接任务调度与权限审批交接"),
    ("logic_os", "veto_validation", "dataflow", "逻辑告警与标的排雷核验"),
    ("fingpt", "automation_gate", "dataflow", "定时研究与人工审批交接"),
    ("capabilities", "automation_gate", "dataflow", "锁定版本技能准入复核"),
    # Gate -> Act
    ("dq_governance", "strategy", "dataflow", "洁净合规数据放行至策略模块"),
    ("veto_validation", "strategy", "dataflow", "硬红线 Veto Gate 拦截/放行仓位"),
    ("automation_gate", "reports", "dataflow", "周期触发报告生产与质量门把关"),
    ("logic_os", "reports", "dataflow", "逻辑裁决一键生成研报草稿"),
    ("strategy", "reports", "dataflow", "策略周报与组合模拟草稿交接"),
    ("reports", "delivery", "dataflow", "审阅通过定稿进入成果中心外发"),
    ("strategy", "delivery", "dataflow", "持仓与风控预警推送渠道"),
    ("strategy", "operations", "dataflow", "策略模拟健康指标与运行遥测上报"),
    ("reports", "operations", "dataflow", "研报工厂期次状态与阻塞告警上报"),
    # Act -> RSI & RSI Feedback Loops
    ("strategy", "rsi_research", "rsi_feedback", "回测与模拟表现进入持续改进环"),
    ("reports", "rsi_research", "rsi_feedback", "研报证据与复核结论沉淀"),
    ("datahub", "rsi_datahub", "rsi_feedback", "工具调用摩擦率与错误采样"),
    ("rsi_datahub", "datahub", "rsi_feedback", "验证通过的路由/别名提案回写 DataHub"),
    ("rsi_research", "logic_os", "rsi_feedback", "策略更正与归因反哺逻辑底座"),
    ("rsi_research", "strategy", "rsi_feedback", "改进后参数与规则回流策略模拟"),
    ("operations", "automation_gate", "dataflow", "服务健康与运行观测反馈调度门"),
)

_CONTROL_CHANNEL_NODES: frozenset[str] = frozenset(
    {"dq_governance", "veto_validation", "automation_gate", "operations"}
)


def _classify_edge_channel(source: str, target: str, kind: str) -> str:
    if kind == "rsi_feedback":
        return "rsi"
    if source in _CONTROL_CHANNEL_NODES or target in _CONTROL_CHANNEL_NODES:
        return "control"
    return "data"


_SPEC_BY_ID: dict[str, _DomainSpec] = {spec.id: spec for spec in DOMAIN_SPECS}
_STATIC_CACHE_LOCK = threading.Lock()
_STATIC_CACHE: dict[str, Any] = {"key": None, "data": None, "root": None, "ts": 0.0}
_STATIC_SCAN_TTL_SEC = 15.0

_GIT_HEAD_CACHE_LOCK = threading.Lock()
_GIT_HEAD_CACHE: dict[str, Any] = {"root": None, "sha": None, "ts": 0.0}
_GIT_HEAD_TTL_SEC = 15.0

_MODULE_STATIC_CACHE_LOCK = threading.Lock()
_MODULE_STATIC_CACHE: dict[tuple[str, str, int], tuple[float, dict[str, Any]]] = {}
_MODULE_STATIC_TTL_SEC = 30.0

# Default partner mapping for live HTTP pulses so every real API call illuminates a concrete cross-layer edge.
_LIVE_EDGE_PARTNER: dict[str, str] = {
    "datahub": "dq_governance",
    "local_store": "assets",
    "knowledge": "logic_os",
    "mcp_bridge": "datahub",
    "dq_governance": "strategy",
    "veto_validation": "strategy",
    "automation_gate": "reports",
    "rsi_datahub": "datahub",
    "logic_os": "veto_validation",
    "fingpt": "automation_gate",
    "capabilities": "fingpt",
    "market": "logic_os",
    "assets": "logic_os",
    "intel": "logic_os",
    "strategy": "rsi_research",
    "reports": "delivery",
    "delivery": "operations",
    "rsi_research": "logic_os",
    "operations": "automation_gate",
}

_IGNORED_OBSERVER_PREFIXES: tuple[str, ...] = (
    "/api/research/operations/architecture-topology",
    "/api/research/operations/architecture-flow",
    "/api/research/resident",
    "/api/research/navigation",
    "/api/research/notifications",
    "/api/research/today",
)

_ACTION_PATH_SEGMENTS: frozenset[str] = frozenset(
    {
        "execute",
        "probes",
        "probe",
        "sync",
        "run",
        "runs",
        "verify",
        "analyze",
        "backtest",
        "refresh",
        "dispatch",
        "generate",
    }
)


class LiveFlowEventBus:
    """Bounded in-memory ring buffer + async SSE fan-out for real-time RWB operations."""

    def __init__(self, maxlen: int = 120) -> None:
        self._lock = threading.Lock()
        self._events: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = (
            set()
        )

    def publish(self, event: dict[str, Any]) -> None:
        if not isinstance(event.get("hops"), list) or not event.get("hops"):
            ev_path = str(event.get("path") or "")
            ev_node = str(event.get("node_id") or "operations")
            ev_target = event.get("target_node_id")
            event = {
                **event,
                "hops": _resolve_event_hops(
                    ev_path, ev_node, str(ev_target) if ev_target else None
                ),
            }
        with self._lock:
            self._events.appendleft(event)
            subs = list(self._subscribers)
        for loop, queue in subs:
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(self._enqueue_nowait, queue, event)
            except RuntimeError:
                continue

    @staticmethod
    def _enqueue_nowait(queue: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    def recent(self, limit: int = 24) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events)[: max(0, limit)]

    def subscribe(self) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        entry = (loop, queue)
        with self._lock:
            self._subscribers.add(entry)
        return entry

    def unsubscribe(
        self, entry: tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]
    ) -> None:
        with self._lock:
            self._subscribers.discard(entry)


_DEFAULT_FLOW_BUS = LiveFlowEventBus()


def get_flow_event_bus(app: Any | None = None) -> LiveFlowEventBus:
    if app is not None:
        state = getattr(app, "state", None)
        if state is not None:
            bus = getattr(state, "architecture_flow_bus", None)
            if isinstance(bus, LiveFlowEventBus):
                return bus
            bus = LiveFlowEventBus()
            state.architecture_flow_bus = bus
            return bus
    return _DEFAULT_FLOW_BUS


def should_observe_flow_path(path: str) -> bool:
    if not path.startswith(("/api/research/", "/mcp")):
        return False
    return not any(path.startswith(prefix) for prefix in _IGNORED_OBSERVER_PREFIXES)


def should_publish_flow_event(*, method: str, path: str, status_code: int) -> bool:
    """Publish only genuine business mutations, execution/compute actions, or >=500 failures."""
    if not should_observe_flow_path(path):
        return False
    if int(status_code) >= 500:
        return True
    normalized_method = method.upper()
    if normalized_method in {"POST", "PUT", "PATCH", "DELETE"}:
        return True
    if normalized_method != "GET":
        return False
    lowered = path.lower().rstrip("/")
    if lowered.startswith("/api/research/operations"):
        return False
    segments = [seg for seg in lowered.split("/") if seg]
    return any(seg in _ACTION_PATH_SEGMENTS for seg in segments)


def record_http_flow_event(
    app: Any | None,
    *,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
) -> dict[str, Any] | None:
    """Record a sanitized live HTTP operation pulse on the architecture flow bus."""
    if not should_publish_flow_event(method=method, path=path, status_code=status_code):
        return None
    node_id = _match_route_domain(path, "")
    if not node_id:
        parts = [p for p in path.split("/") if p]
        bucket = (
            parts[2] if len(parts) >= 3 and parts[0] == "api" and parts[1] == "research" else "misc"
        )
        node_id = f"discovered_{bucket.replace('-', '_')}"
    target_node_id = _LIVE_EDGE_PARTNER.get(node_id)
    tone = "danger" if status_code >= 400 else "warning" if duration_ms >= 1200.0 else "success"
    short_path = path.removeprefix("/api/research") or path
    if len(short_path) > 48:
        short_path = short_path[:45] + "..."
    event = {
        "id": f"live-{uuid4().hex[:10]}",
        "node_id": node_id,
        "target_node_id": target_node_id,
        "hops": _resolve_event_hops(path, node_id, target_node_id),
        "kind": "live_http",
        "method": method.upper(),
        "path": short_path,
        "status_code": int(status_code),
        "duration_ms": round(float(duration_ms), 1),
        "tone": tone,
        "title": f"{method.upper()} {short_path}",
        "detail": f"HTTP {int(status_code)} · {round(float(duration_ms), 1)}ms",
        "at": datetime.now(UTC).isoformat(),
    }
    get_flow_event_bus(app).publish(event)
    return event


def _match_route_domain(path: str, module_name: str) -> str | None:
    best_id: str | None = None
    best_len = -1
    for spec in DOMAIN_SPECS:
        for prefix in spec.route_prefixes:
            if (path == prefix or path.startswith((prefix + "/", prefix))) and len(
                prefix
            ) > best_len:
                best_len = len(prefix)
                best_id = spec.id
    if best_id is not None:
        return best_id
    # Fallback match by Python module path under app.research_web.*
    rel_mod = module_name.removeprefix("app.research_web.").replace(".", "/")
    for spec in DOMAIN_SPECS:
        for py_prefix in spec.py_prefixes:
            normalized = py_prefix.removesuffix(".py")
            if rel_mod == normalized or rel_mod.startswith(normalized):
                return spec.id
    return None


def _match_py_file_domain(rel_path: str) -> str | None:
    best_id: str | None = None
    best_len = -1
    for spec in DOMAIN_SPECS:
        for prefix in spec.py_prefixes:
            if (rel_path == prefix or rel_path.startswith(prefix)) and len(prefix) > best_len:
                best_len = len(prefix)
                best_id = spec.id
    return best_id


def _resolve_import_target(file_rel: str, module: str | None, level: int) -> str | None:
    if level > 0:
        parts = list(Path(file_rel).parts[:-1])
        up = level - 1
        if up > len(parts):
            return None
        base = parts[: len(parts) - up] if up > 0 else parts
        if module:
            base.extend(module.split("."))
        return "/".join(base)
    if module and module.startswith("app.research_web."):
        return module.removeprefix("app.research_web.").replace(".", "/")
    return None


def _scan_static_codebase() -> dict[str, Any]:
    """Scan Python files under app/research_web and compute AST cross-domain edges."""
    now = time.monotonic()
    root_str = str(_PACKAGE_ROOT)
    with _STATIC_CACHE_LOCK:
        if (
            _STATIC_CACHE["data"] is not None
            and _STATIC_CACHE["root"] == root_str
            and (now - float(_STATIC_CACHE["ts"])) < _STATIC_SCAN_TTL_SEC
        ):
            return _STATIC_CACHE["data"]

    py_files: list[Path] = []
    max_mtime_ns = 0
    try:
        for path in sorted(_PACKAGE_ROOT.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            try:
                st = path.stat()
            except OSError:
                continue
            py_files.append(path)
            max_mtime_ns = max(max_mtime_ns, st.st_mtime_ns)
    except OSError as exc:
        log.warning("architecture_topology_scan_failed", error_type=type(exc).__name__)
        return {
            "files_by_domain": {},
            "ui_files_by_domain": {},
            "ast_edges": {},
            "total_py_files": 0,
            "total_py_lines": 0,
            "max_mtime_ns": 0,
        }

    cache_key = (root_str, len(py_files), max_mtime_ns)
    with _STATIC_CACHE_LOCK:
        if _STATIC_CACHE["key"] == cache_key and _STATIC_CACHE["data"] is not None:
            _STATIC_CACHE["ts"] = now
            return _STATIC_CACHE["data"]

    files_by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    ast_edges: Counter[tuple[str, str]] = Counter()
    total_lines = 0

    for path in py_files:
        rel = path.relative_to(_PACKAGE_ROOT).as_posix()
        domain_id = _match_py_file_domain(rel)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        total_lines += lines
        if domain_id is not None:
            files_by_domain[domain_id].append(
                {
                    "path": f"app/research_web/{rel}",
                    "lines": lines,
                }
            )
            try:
                tree = ast.parse(text, filename=rel)
            except SyntaxError:
                continue
            seen_targets: set[str] = set()
            for node in ast.walk(tree):
                target_rel: str | None = None
                if isinstance(node, ast.ImportFrom):
                    target_rel = _resolve_import_target(rel, node.module, node.level)
                    if target_rel == "" and node.names:
                        for alias in node.names:
                            cand = _resolve_import_target(rel, alias.name, node.level)
                            if cand:
                                target_dom = _match_py_file_domain(cand) or _match_py_file_domain(
                                    cand + ".py"
                                )
                                if target_dom and target_dom != domain_id:
                                    seen_targets.add(target_dom)
                        continue
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        cand = _resolve_import_target(rel, alias.name, 0)
                        if cand:
                            target_dom = _match_py_file_domain(cand) or _match_py_file_domain(
                                cand + ".py"
                            )
                            if target_dom and target_dom != domain_id:
                                seen_targets.add(target_dom)
                    continue
                if target_rel:
                    target_dom = (
                        _match_py_file_domain(target_rel)
                        or _match_py_file_domain(target_rel + ".py")
                        or _match_py_file_domain(target_rel + "/")
                    )
                    if target_dom and target_dom != domain_id:
                        seen_targets.add(target_dom)
            for target_dom in seen_targets:
                ast_edges[(domain_id, target_dom)] += 1

    ui_files_by_domain: dict[str, list[str]] = {}
    for spec in DOMAIN_SPECS:
        resolved_ui: list[str] = []
        for entry in spec.ui_files:
            candidate = _UI_SRC_ROOT / entry
            if candidate.is_dir():
                for child in sorted(candidate.glob("*.ts*"))[:8]:
                    resolved_ui.append(
                        f"app/research_web/ui_frontend/src/{child.relative_to(_UI_SRC_ROOT).as_posix()}"
                    )
            elif candidate.is_file():
                resolved_ui.append(f"app/research_web/ui_frontend/src/{entry}")
        ui_files_by_domain[spec.id] = resolved_ui

    result = {
        "files_by_domain": {
            k: sorted(v, key=lambda x: -x["lines"]) for k, v in files_by_domain.items()
        },
        "ui_files_by_domain": ui_files_by_domain,
        "ast_edges": dict(ast_edges),
        "total_py_files": len(py_files),
        "total_py_lines": total_lines,
        "max_mtime_ns": max_mtime_ns,
    }
    with _STATIC_CACHE_LOCK:
        _STATIC_CACHE["key"] = cache_key
        _STATIC_CACHE["data"] = result
        _STATIC_CACHE["root"] = root_str
        _STATIC_CACHE["ts"] = time.monotonic()
    return result


def _read_git_head() -> str | None:
    now = time.monotonic()
    root_str = str(_REPO_ROOT)
    with _GIT_HEAD_CACHE_LOCK:
        if (
            _GIT_HEAD_CACHE["root"] == root_str
            and (now - float(_GIT_HEAD_CACHE["ts"])) < _GIT_HEAD_TTL_SEC
        ):
            return _GIT_HEAD_CACHE["sha"]
    sha: str | None = None
    try:
        proc = subprocess.run(
            [_resolve_git_binary(), "rev-parse", "--short", "HEAD"],
            cwd=root_str,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        raw = proc.stdout.strip()
        sha = raw if proc.returncode == 0 and raw else None
    except Exception:  # noqa: BLE001 - optional metadata when running outside git
        sha = None
    with _GIT_HEAD_CACHE_LOCK:
        _GIT_HEAD_CACHE["root"] = root_str
        _GIT_HEAD_CACHE["sha"] = sha
        _GIT_HEAD_CACHE["ts"] = now
    return sha


def _iso_from_epoch(value: Any) -> str:
    if isinstance(value, (int, float)) and value > 0:
        sec = value / 1000.0 if value > 10_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(sec, tz=UTC).isoformat()
        except (OSError, OverflowError, ValueError):
            pass
    if isinstance(value, str) and value.strip():
        return value.strip()
    return datetime.now(UTC).isoformat()


_WORKFLOW_SLUG_LABELS: dict[str, str] = {
    "chinext-50-weekly": "创业板50周报",
    "chinext_50_weekly": "创业板50周报",
    "chinext50-weekly": "创业板50周报",
    "etf-weekly-strategy": "ETF周度策略",
    "etf_weekly_strategy": "ETF周度策略",
    "etf-weekly": "ETF周报",
    "macro-weekly": "宏观周报",
    "market-weekly": "市场全景周报",
    "market-daily": "市场每日简报",
    "sector-rotation": "板块轮动周报",
    "gold-weekly": "黄金框架周报",
    "dollar-weekly": "美元框架周报",
    "portfolio-weekly": "组合复盘周报",
}

_HTTP_PATH_ACTION_LABELS: tuple[tuple[str, str], ...] = (
    ("get_index_quote", "指数行情"),
    ("get_financial_news", "财经快讯"),
    ("get_stock_kline", "行情K线"),
    ("get_kline", "行情K线"),
    ("get_quote", "实时行情"),
    ("/data/probes", "数据源探针"),
    ("/probes", "数据源探针"),
    ("/probe", "数据源探针"),
    ("/data/tools/", "数据取数"),
    ("/fingpt", "FinGPT 推理"),
    ("/harness", "FinGPT 推理"),
    ("/sessions", "FinGPT 推理"),
    ("/report-workflows", "报告生成"),
    ("/report-runs", "报告生成"),
    ("/reports", "报告生成"),
    ("/logic", "Logic 裁决"),
    ("/frameworks", "Logic 裁决"),
    ("/rsi", "RSI 评估"),
    ("/market", "市场全景"),
    ("/assets", "资产终端"),
    ("/intel", "情报采集"),
    ("/discovery", "情报采集"),
    ("/events", "情报采集"),
    ("/automation", "调度执行"),
    ("/delivery", "成果外发"),
    ("/local-store", "研究湖同步"),
    ("/pit", "研究湖同步"),
    ("/knowledge", "知识检索"),
    ("/mcp", "MCP 调用"),
)


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


_SOURCE_SHORT_NAMES: tuple[tuple[str, str], ...] = (
    ("东方财富公开市场行情", "东方财富"),
    ("东方财富", "东方财富"),
    ("中国证券网", "中证网"),
    ("财联社电报", "财联社"),
    ("财联社快讯", "财联社"),
    ("纽约联邦储备银行", "纽约联储"),
    ("纽约联储", "纽约联储"),
    ("世界黄金协会", "黄金协会"),
    ("美国经济分析局", "美经济局"),
    ("腾讯行情", "腾讯行情"),
    ("腾讯日线", "腾讯行情"),
    ("新浪财经", "新浪财经"),
)

_TICKER_PAREN_RE = re.compile(r"\s*[（(][A-Za-z0-9._\-]{2,16}[)）]")
_UNCLOSED_PAREN_RE = re.compile(r"\s*[（(][^）)]*$")


def _shorten_source_name(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        return "数据源"
    for pat, short in _SOURCE_SHORT_NAMES:
        if pat in cleaned:
            return short
    for suffix in ("公开市场行情", "公开行情", "金融数据", "数据接口", "行情源"):
        if cleaned.endswith(suffix) and len(cleaned) > len(suffix) + 1:
            cleaned = cleaned[: -len(suffix)].strip()
    return cleaned[:8] if len(cleaned) > 8 and _has_chinese(cleaned) else cleaned[:10]


def _compact_failure_reason(raw: str) -> str:
    low = str(raw or "").strip().lower()
    if not low:
        return "异常"
    if "blocked_dependency" in low or "missing_dependency" in low or "dependency" in low:
        return "缺依赖"
    if "stale" in low:
        return "陈旧"
    if "unconfigured" in low or "missing_credential" in low or "credential" in low:
        return "未配凭据"
    if "auth_failed" in low or "unauthorized" in low or "token" in low:
        return "鉴权失败"
    if "timeout" in low or "timed_out" in low:
        return "超时"
    if "rate_limit" in low or "429" in low or "quota" in low:
        return "限流"
    if "network" in low or "connection" in low or "unreachable" in low or "dns" in low:
        return "断连"
    if "forbidden" in low or "not_allowed" in low or "disabled" in low:
        return "未授权"
    if "empty" in low or "no_data" in low:
        return "无数据"
    return "异常"


def _format_compact_source_tag(name: str, reason: str) -> str:
    short = _shorten_source_name(name)
    tag = _compact_failure_reason(reason)
    if short and short[-1].isascii():
        return f"{short} {tag}"
    return f"{short}{tag}"


def _compact_session_issue_title(raw_title: Any) -> str:
    text = str(raw_title or "").strip()
    for prefix in (
        "FinGPT 推理中断：",
        "FinGPT 推理中断:",
        "FinGPT 会话失败：",
        "FinGPT 推理：",
        "FinGPT · ",
    ):
        if text.startswith(prefix):
            text = text[len(prefix) :].strip()
    text = _TICKER_PAREN_RE.sub("", text)
    text = _UNCLOSED_PAREN_RE.sub("", text)
    text = text.strip().rstrip(" (（·:：-、,，")
    if not text:
        text = "未命名会话"
    prefix = "FinGPT · "
    max_body = max(4, 14 - len(prefix))
    if len(text) > max_body:
        text = text[:max_body].rstrip(" (（·:：-、,，")
    return f"{prefix}{text}"


def _translate_failure_reason(raw: str) -> str:
    cleaned = str(raw or "").strip()
    if not cleaned:
        return "链路不可用"
    low = cleaned.lower()
    if "blocked_dependency" in low or "missing_dependency" in low or "dependency" in low:
        return "缺本地依赖"
    if "stale" in low:
        return "归档陈旧"
    if "unconfigured" in low or "missing_credential" in low or "credential" in low:
        return "未配凭据"
    if "auth_failed" in low or "unauthorized" in low or "token" in low:
        return "鉴权失败"
    if "timeout" in low or "timed_out" in low:
        return "响应超时"
    if "rate_limit" in low or "429" in low or "quota" in low:
        return "上游限流"
    if "network" in low or "connection" in low or "unreachable" in low or "dns" in low:
        return "网络不可达"
    if "forbidden" in low or "not_allowed" in low or "disabled" in low:
        return "未授权启用"
    if "empty" in low or "no_data" in low:
        return "暂无返回数据"
    if low in {"error", "unhealthy", "failed"}:
        return "探针异常"
    if _has_chinese(cleaned):
        return cleaned
    return "链路不可用"


def _translate_status_text(status: str) -> str:
    st = str(status or "").strip().lower()
    mapping = {
        "running": "运行中",
        "streaming": "推理中",
        "in_progress": "进行中",
        "dispatched": "生成中",
        "generating": "生成中",
        "queued": "排队中",
        "pending": "待处理",
        "awaiting_review": "待人工审阅",
        "blocked_data": "必需数据缺失",
        "failed": "执行失败",
        "error": "执行失败",
        "needs_attention": "需人工介入",
        "completed": "已完成",
        "succeeded": "已完成",
        "published": "已发布",
        "delivered": "已外发",
        "ready": "已就绪",
    }
    return mapping.get(st, "处理中")


def _clean_error_detail(raw: Any, *, fallback: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return fallback
    low = text.lower()
    if low in {"failed", "error", "blocked_data", "awaiting_review", "needs_attention"}:
        return fallback
    if low.startswith("状态 "):
        return fallback
    if any(
        tok in low
        for tok in (
            "blocked_dependency",
            "stale",
            "timeout",
            "rate_limit",
            "auth_failed",
            "unconfigured",
        )
    ):
        return _translate_failure_reason(text)
    if _has_chinese(text):
        return text[:72]
    return fallback


def _translate_workflow_name(
    workflow_id: str,
    workflows_map: dict[str, Any] | None = None,
    fallback_label: str = "",
) -> str:
    wf_id = str(workflow_id or "").strip()
    if isinstance(workflows_map, dict) and wf_id in workflows_map:
        wrow = workflows_map.get(wf_id)
        if isinstance(wrow, dict):
            wtitle = str(wrow.get("title") or wrow.get("name") or "").strip()
            if wtitle and _has_chinese(wtitle):
                return wtitle
    low = wf_id.lower()
    if low in _WORKFLOW_SLUG_LABELS:
        return _WORKFLOW_SLUG_LABELS[low]
    for slug, label in _WORKFLOW_SLUG_LABELS.items():
        if slug in low:
            return label
    if wf_id and _has_chinese(wf_id):
        return wf_id
    if fallback_label and _has_chinese(fallback_label):
        return fallback_label
    if "chinext" in low:
        return "创业板50周报"
    if "etf" in low and "week" in low:
        return "ETF周度策略"
    if "weekly" in low:
        return "周期研报"
    if "daily" in low:
        return "每日研报"
    if "monthly" in low:
        return "月度研报"
    return "专题研报"


def _translate_automation_kind(kind: Any) -> str:
    raw = str(kind or "").strip()
    if not raw:
        return "自动化任务"
    if _has_chinese(raw):
        return raw
    low = raw.lower()
    mapping = {
        "research_update": "研究更新",
        "announcement": "公告事件",
        "schedule": "定时调度",
        "cron": "定时调度",
        "price_alert": "行情提醒",
        "alert": "风控提醒",
        "report": "研报触发",
        "event": "事件订阅",
    }
    return mapping.get(low, "自动化任务")


def _translate_http_bus_event(
    ev: dict[str, Any],
    node_short_map: dict[str, str],
) -> tuple[str, str]:
    raw_path = str(ev.get("path") or "").lower()
    ev_node = str(ev.get("node_id") or "operations")
    target_node = str(ev.get("target_node_id") or "")
    src_label = node_short_map.get(ev_node, ev_node)
    dst_label = node_short_map.get(target_node, "") if target_node else ""

    title = ""
    for token, cn_label in _HTTP_PATH_ACTION_LABELS:
        if token in raw_path:
            title = cn_label
            break
    if not title:
        title = f"{src_label}执行"

    route_part = f"{src_label} → {dst_label}" if dst_label and dst_label != src_label else src_label
    dur = ev.get("duration_ms")
    dur_part = f"{round(float(dur))}ms" if isinstance(dur, (int, float)) and dur >= 0 else ""
    status_code = int(ev.get("status_code") or 200)
    if status_code >= 400:
        detail = f"{route_part} · 执行失败" + (f" ({dur_part})" if dur_part else "")
    else:
        detail = f"{route_part} · {dur_part}" if dur_part else route_part
    return title, detail


def _dedupe_live_brief_items(
    items: list[dict[str, Any]],
    *,
    mode: str,
) -> list[dict[str, Any]]:
    """Deduplicate brief items cleanly while preserving executive Chinese labels."""
    if mode == "blockers":
        grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        order: list[tuple[str, str, str]] = []
        for raw in items:
            target_key = str(raw.get("_group_key") or raw.get("title") or "").strip()
            key = (str(raw.get("node_id") or ""), str(raw.get("status") or ""), target_key)
            if key not in grouped:
                grouped[key] = []
                order.append(key)
            grouped[key].append(raw)
        result: list[dict[str, Any]] = []
        for key in order:
            bucket = grouped[key]
            bucket.sort(key=lambda it: str(it.get("at") or ""), reverse=True)
            latest = {k: v for k, v in bucket[0].items() if not k.startswith("_")}
            count = len(bucket)
            if count > 1:
                base_title = str(latest.get("title") or "").split(" ×")[0].strip()
                latest["title"] = f"{base_title} ×{count}"
                st = str(latest.get("status") or "")
                if st == "blocked_data":
                    latest["detail"] = f"{count} 期必需数据缺失"
                elif st == "awaiting_review":
                    latest["detail"] = f"{count} 期草稿待人工审阅"
                else:
                    latest["detail"] = f"{count} 项待处理 · {latest.get('detail', '')}".rstrip(" ·")
            result.append(latest)
        return result

    # For `doing` / `issues` / `tasks`: keep latest timestamp per (node_id, title)
    best_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    order_simple: list[tuple[str, str]] = []
    for raw in items:
        clean = {k: v for k, v in raw.items() if not k.startswith("_")}
        key = (str(clean.get("node_id") or ""), str(clean.get("title") or "").strip())
        if key not in best_by_key:
            best_by_key[key] = clean
            order_simple.append(key)
        elif str(clean.get("at") or "") > str(best_by_key[key].get("at") or ""):
            best_by_key[key] = clean
    return [best_by_key[k] for k in order_simple]


_TASK_DOMAIN_LABELS: dict[str, str] = {
    "frameworks": "宏观框架",
    "framework": "宏观框架",
    "market": "市场全景",
    "assets": "资产行情",
    "asset": "资产行情",
    "reports": "周期研报",
    "report": "周期研报",
    "intel": "情报采集",
    "discovery": "情报采集",
    "events": "财经事件",
    "logic": "逻辑底座",
    "datahub": "多源取数",
    "knowledge": "知识检索",
    "local_store": "研究湖同步",
    "pit": "研究湖同步",
    "strategy": "策略模拟",
    "fingpt": "深度研究",
    "sessions": "深度研究",
    "delivery": "成果外发",
    "rsi": "RSI 演化",
}


def _format_active_task_detail(keys: list[Any], *, domain_fallback: str) -> str:
    """Format in-flight async task keys into concise executive Chinese (never raw Python tuple repr)."""
    count = len(keys)
    domains: list[str] = []
    for key in keys:
        head = key[0] if isinstance(key, (tuple, list)) and key else key
        raw = str(head or "").strip()
        if not raw:
            continue
        low = raw.lower()
        label = _TASK_DOMAIN_LABELS.get(low)
        if not label:
            for slug, cn in _TASK_DOMAIN_LABELS.items():
                if slug in low:
                    label = cn
                    break
        if not label and _has_chinese(raw) and "(" not in raw and "'" not in raw:
            label = raw[:16]
        if label and label not in domains:
            domains.append(label)
    if domains:
        prefix = "、".join(domains[:3])
        return f"{prefix} · {count} 项{domain_fallback}任务执行中"
    return f"{count} 项{domain_fallback}任务执行中"


_GATE_AUTONOMY_REASONS: dict[str, str] = {
    "dq_governance": "数据源准入与成熟度晋升需人工复核，放开低风险白名单可提速",
    "reports": "周期研报终稿需人工审阅，对全绿无缺数期次可开放自动定稿",
    "automation_gate": "自动化事件与高风险外发受人工审批门约束，可对只读分析免审",
    "rsi_research": "研究级 RSI 7 步闭环受全局熔断与复核门约束，可建立沙箱自动复核",
}

_PIPELINE_HOPS_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("get_index_quote", ("datahub", "dq_governance", "market")),
    ("get_financial_news", ("datahub", "dq_governance", "intel")),
    ("get_stock_kline", ("datahub", "dq_governance", "assets")),
    ("get_kline", ("datahub", "dq_governance", "assets")),
    ("get_quote", ("datahub", "dq_governance", "assets")),
    ("/market", ("datahub", "dq_governance", "market")),
    ("/intel", ("datahub", "dq_governance", "intel")),
    ("/discovery", ("datahub", "dq_governance", "intel")),
    ("/events", ("datahub", "dq_governance", "intel")),
    ("/assets", ("datahub", "dq_governance", "assets")),
    ("/fingpt", ("datahub", "logic_os", "fingpt")),
    ("/sessions", ("datahub", "logic_os", "fingpt")),
    ("/harness", ("datahub", "logic_os", "fingpt")),
    ("/report-workflows", ("datahub", "dq_governance", "strategy", "reports")),
    ("/report-runs", ("datahub", "dq_governance", "strategy", "reports")),
    ("/reports", ("datahub", "dq_governance", "strategy", "reports")),
    ("/rsi", ("datahub", "rsi_datahub", "rsi_research")),
    ("/logic", ("datahub", "market", "logic_os")),
    ("/frameworks", ("datahub", "market", "logic_os")),
    ("/automation", ("fingpt", "automation_gate", "reports")),
    ("/delivery", ("reports", "delivery", "operations")),
    ("/local-store", ("datahub", "local_store", "strategy")),
    ("/pit", ("datahub", "local_store", "strategy")),
    ("/knowledge", ("knowledge", "logic_os", "fingpt")),
    ("/data/tools/", ("datahub", "dq_governance", "strategy")),
    ("/probes", ("datahub", "dq_governance", "strategy")),
    ("/probe", ("datahub", "dq_governance", "strategy")),
)

_CODE_PEEK_ALLOWED_EXTS: frozenset[str] = frozenset({".py", ".ts", ".tsx", ".mjs", ".css"})
_CODE_PEEK_FORBIDDEN_TOKENS: tuple[str, ...] = (
    ".env",
    "secret",
    "credential",
    "keychain",
    ".sqlite",
    ".db",
)
_INLINE_SECRET_RE = re.compile(
    r"""((?:api[_-]?key|secret|password|passwd|bearer|token)\s*[:=]\s*["'])([^"'\n]{4,})(["'])""",
    re.IGNORECASE,
)
_TS_EXPORT_SYMBOL_RE = re.compile(
    r"^\s*export\s+(?:default\s+)?(?:async\s+)?(function|class|interface|type|const)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_CSS_SELECTOR_RE = re.compile(r"^\s*(\.rwb-[A-Za-z0-9_-]+)")


def _resolve_event_hops(path: str, node_id: str, target_node_id: str | None) -> list[str]:
    low = str(path or "").lower()
    for token, hops in _PIPELINE_HOPS_RULES:
        if token in low:
            return list(hops)
    if target_node_id and target_node_id != node_id:
        return [node_id, target_node_id]
    return [node_id]


_UI_FRONTEND_DOMAIN_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("datahub", "datahub"),
    ("data-", "datahub"),
    ("source", "datahub"),
    ("fingpt", "fingpt"),
    ("chat", "fingpt"),
    ("session", "fingpt"),
    ("project", "fingpt"),
    ("report", "reports"),
    ("workflow", "reports"),
    ("market", "market"),
    ("asset", "assets"),
    ("f9", "assets"),
    ("intel", "intel"),
    ("news", "intel"),
    ("event", "intel"),
    ("calendar", "intel"),
    ("logic", "logic_os"),
    ("framework", "logic_os"),
    ("dossier", "logic_os"),
    ("rsi", "rsi_research"),
    ("strategy", "strategy"),
    ("simulation", "strategy"),
    ("portfolio", "strategy"),
    ("delivery", "delivery"),
    ("knowledge", "knowledge"),
    ("wiki", "knowledge"),
    ("capability", "capabilities"),
    ("skill", "capabilities"),
    ("plugin", "capabilities"),
    ("automation", "automation_gate"),
    ("schedule", "automation_gate"),
    ("architecture", "operations"),
    ("today", "operations"),
    ("overview", "operations"),
    ("styles/", "operations"),
    ("shell", "operations"),
    ("app.", "operations"),
    ("nav", "operations"),
    ("dock", "operations"),
    ("rail", "operations"),
    ("topbar", "operations"),
    ("popover", "operations"),
    ("workbench", "operations"),
)

_CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(feat|fix|refactor|perf|docs|chore|style|test|build|ci)(?:\([^)]*\))?!?\s*:\s*(.*)$",
    re.IGNORECASE,
)

_CHANGE_TYPE_LABELS: dict[str, str] = {
    "feat": "新增",
    "fix": "修复",
    "refactor": "重构",
    "perf": "优化",
    "docs": "文档",
    "chore": "维护",
    "wip": "当前改动",
}

_COMMIT_CONCEPT_ZH: tuple[tuple[tuple[str, ...], str], ...] = (
    (("scrollbar", "header clipping", "dock flyout", "flyout"), "侧栏弹层与顶栏样式"),
    (("pinyin", "gb2312", "gbk"), "全字库中文拼音搜索"),
    (("secondary sidebar",), "次级侧边栏显示"),
    (("projects workspace",), "专题工作区界面"),
    (("architecture map", "atlas"), "架构文档与模块索引"),
    (("sensitivity matrix", "parameter grid sensitivity"), "RSI 二维参数敏感度矩阵"),
    (("sensitivity",), "RSI 参数敏感度分析"),
    (("reports dock",), "报告入口导航"),
    (("rule recognition", "benchmark", "indicator"), "指标规则识别与策略基准"),
    (("rebalance", "position drift"), "月度调仓建议与持仓偏离诊断"),
    (("limit alerts", "paused or ended", "alert", "pause"), "暂停任务告警控制"),
    (("megafile", "dockerfile", "split "), "核心大文件拆分与构建精简"),
    (("rbac", "multiuser", "rate-limit", "audit"), "多用户权限、审计与限流"),
    (("tracing", "observability", "telemetry", "heartbeat"), "全链路观测、缓存与慢查询监控"),
    (("datahub", "probe", "source"), "数据源治理与健康探针"),
    (("fingpt",), "FinGPT 推理编排"),
    (("logic",), "Logic OS 逻辑引擎"),
    (("topology", "architecture", "overview"), "全景架构流视图"),
)


def _count_cjk_chars(text: str) -> int:
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")


def _summarize_commit_zh(
    subject: str,
    touched_nodes: list[str],
    files_changed: int,
) -> tuple[str, str, str, str]:
    """Translate raw git subject into executive Chinese (change_type, change_label, title_zh, summary_zh)."""
    raw = str(subject or "").strip()
    change_type = "chore"
    body = raw
    m = _CONVENTIONAL_COMMIT_RE.match(raw)
    if m:
        raw_kind = m.group(1).lower()
        body = m.group(2).strip()
        if raw_kind in {"feat", "fix", "refactor", "perf", "docs", "chore"}:
            change_type = raw_kind
        elif raw_kind == "style":
            change_type = "perf"
        else:
            change_type = "chore"
    else:
        low_raw = raw.lower()
        if low_raw.startswith(("fix", "bugfix", "hotfix")):
            change_type = "fix"
        elif low_raw.startswith(("feat", "add ")):
            change_type = "feat"
        elif low_raw.startswith("refactor"):
            change_type = "refactor"
        elif low_raw.startswith("perf"):
            change_type = "perf"
        elif low_raw.startswith("docs"):
            change_type = "docs"

    change_label = _CHANGE_TYPE_LABELS.get(change_type, "维护")
    summary_zh = (
        f"涉及 {len(touched_nodes)} 个模块 · 改 {files_changed} 文件"
        if touched_nodes
        else f"改 {files_changed} 文件"
    )

    if _count_cjk_chars(body) >= 3:
        return change_type, change_label, body, summary_zh

    low_body = f"{raw.lower()} {body.lower()}"
    concept_zh = ""
    for keywords, label_zh in _COMMIT_CONCEPT_ZH:
        if any(kw in low_body for kw in keywords):
            concept_zh = label_zh
            break

    if concept_zh:
        verb = "同步" if change_type == "docs" else change_label
        spacer = " " if concept_zh[0].isascii() else ""
        title_zh = f"{verb}{spacer}{concept_zh}"
    elif touched_nodes:
        short_map = {spec.id: spec.short_title for spec in DOMAIN_SPECS}
        mod_names = "、".join(short_map.get(nid, nid) for nid in touched_nodes[:2])
        title_zh = f"{change_label}{mod_names}能力与实现"
    elif change_type == "docs":
        title_zh = "更新架构与项目说明文档"
    else:
        title_zh = f"{change_label}系统基础能力与配置"

    return change_type, change_label, title_zh, summary_zh


def _match_repo_file_domain(repo_rel_path: str) -> str | None:
    rel = str(repo_rel_path or "").strip().lstrip("/")
    if not rel.startswith("app/research_web/"):
        return None
    under_pkg = rel.removeprefix("app/research_web/")
    if under_pkg.startswith("ui_frontend/src/"):
        ui_rel = under_pkg.removeprefix("ui_frontend/src/")
        best_id: str | None = None
        best_len = -1
        for spec in DOMAIN_SPECS:
            for ui_entry in spec.ui_files:
                if (ui_rel == ui_entry or ui_rel.startswith(ui_entry)) and len(ui_entry) > best_len:
                    best_len = len(ui_entry)
                    best_id = spec.id
        if best_id is not None:
            return best_id
        ui_low = ui_rel.lower()
        for kw, dom_id in _UI_FRONTEND_DOMAIN_KEYWORDS:
            if kw in ui_low:
                return dom_id
        return None
    if under_pkg.startswith("ui/") or under_pkg == "navigation.py":
        return "operations"
    dom = _match_py_file_domain(under_pkg)
    if dom:
        return dom
    for mod_id, mod_spec in _MODULE_INTERNAL_SPECS.items():
        for extra_prefix in mod_spec.extra_py_prefixes:
            if under_pkg == extra_prefix or under_pkg.startswith(extra_prefix):
                return mod_id
    return None


def _resolve_git_binary() -> str:
    mac_git = Path("/usr/bin/git")
    return str(mac_git) if mac_git.is_file() else "git"


def _collect_working_tree_commit_entry() -> dict[str, Any] | None:
    """Inspect live uncommitted changes under app/research_web/ for the top history entry."""
    git_bin = _resolve_git_binary()
    touched_order: list[str] = []
    seen_files: set[str] = set()
    changed_file_rows: list[dict[str, Any]] = []
    insertions = 0
    deletions = 0

    try:
        diff_proc = subprocess.run(
            [git_bin, "diff", "--numstat", "HEAD"],
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if diff_proc.returncode == 0 and diff_proc.stdout.strip():
            for raw_line in diff_proc.stdout.splitlines():
                cols = raw_line.split("\t")
                if len(cols) < 3:
                    continue
                ins_raw, del_raw, path_raw = cols[0].strip(), cols[1].strip(), cols[2].strip()
                clean_path = re.sub(r"\{[^}]*=>\s*([^}]*)\}", r"\1", path_raw).replace("//", "/")
                dom = _match_repo_file_domain(clean_path)
                if not dom:
                    continue
                seen_files.add(clean_path)
                ins_n = int(ins_raw) if ins_raw.isdigit() else 0
                del_n = int(del_raw) if del_raw.isdigit() else 0
                insertions += ins_n
                deletions += del_n
                changed_file_rows.append(
                    {
                        "path": clean_path,
                        "basename": Path(clean_path).name,
                        "insertions": ins_n,
                        "deletions": del_n,
                        "node_id": dom,
                    }
                )
                if dom not in touched_order:
                    touched_order.append(dom)
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_working_tree_diff_skipped", error_type=type(exc).__name__)
        return None

    try:
        untracked_proc = subprocess.run(
            [git_bin, "ls-files", "--others", "--exclude-standard", "--", "app/research_web"],
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        if untracked_proc.returncode == 0 and untracked_proc.stdout.strip():
            for raw_line in untracked_proc.stdout.splitlines():
                clean_path = raw_line.strip()
                if not clean_path or clean_path in seen_files:
                    continue
                dom = _match_repo_file_domain(clean_path)
                if not dom:
                    continue
                seen_files.add(clean_path)
                line_est = 0
                try:
                    full_p = _REPO_ROOT / clean_path
                    if full_p.is_file() and full_p.stat().st_size < 512_000:
                        line_est = full_p.read_text(encoding="utf-8", errors="replace").count("\n")
                except OSError:
                    line_est = 0
                insertions += line_est
                changed_file_rows.append(
                    {
                        "path": clean_path,
                        "basename": Path(clean_path).name,
                        "insertions": line_est,
                        "deletions": 0,
                        "node_id": dom,
                    }
                )
                if dom not in touched_order:
                    touched_order.append(dom)
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_working_tree_untracked_skipped", error_type=type(exc).__name__)

    if not touched_order:
        return None

    changed_file_rows.sort(
        key=lambda item: (-(item["insertions"] + item["deletions"]), item["path"])
    )

    short_map = {spec.id: spec.short_title for spec in DOMAIN_SPECS}
    if len(touched_order) <= 2:
        mod_text = "与".join(short_map.get(nid, nid) for nid in touched_order)
        title_zh = f"当前未提交改动：{mod_text}"
    else:
        title_zh = f"当前未提交改动（涉及 {len(touched_order)} 个模块）"

    files_changed = len(seen_files)
    return {
        "sha": "working-tree",
        "short_sha": "当前",
        "committed_at": datetime.now(UTC).isoformat(),
        "subject": title_zh,
        "touched_nodes": touched_order,
        "changed_files": changed_file_rows[:8],
        "files_changed": files_changed,
        "insertions": insertions,
        "deletions": deletions,
        "change_type": "wip",
        "change_label": "当前改动",
        "title_zh": title_zh,
        "summary_zh": f"共修改 {files_changed} 个文件 · 点击高亮受影响模块",
        "is_working_tree": True,
    }


def build_architecture_git_history(limit: int = 6) -> dict[str, Any]:
    """Return live working-tree + recent non-merge git commits mapped to Chinese architecture summaries."""
    clamped = max(1, min(12, int(limit)))
    results: list[dict[str, Any]] = []

    wip_entry = _collect_working_tree_commit_entry()
    if wip_entry is not None:
        results.append(wip_entry)

    try:
        proc = subprocess.run(
            [
                _resolve_git_binary(),
                "log",
                "--no-merges",
                f"-n{clamped * 3}",
                "--numstat",
                "--format=@@@%H|%h|%cI|%s",
            ],
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=8.0,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_git_history_unavailable", error_type=type(exc).__name__)
        return {"commits": results[:clamped]}
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"commits": results[:clamped]}

    parsed_commits: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    touched_order: list[str] = []
    current_files: list[dict[str, Any]] = []

    def _flush() -> None:
        nonlocal current, touched_order, current_files
        if current is not None and current["files_changed"] > 0:
            current["touched_nodes"] = list(touched_order)
            current_files.sort(
                key=lambda item: (-(item["insertions"] + item["deletions"]), item["path"])
            )
            current["changed_files"] = current_files[:8]
            ctype, clabel, title_zh, summary_zh = _summarize_commit_zh(
                current["subject"],
                current["touched_nodes"],
                current["files_changed"],
            )
            current["change_type"] = ctype
            current["change_label"] = clabel
            current["title_zh"] = title_zh
            current["summary_zh"] = summary_zh
            current["is_working_tree"] = False
            parsed_commits.append(current)
        current = None
        touched_order = []
        current_files = []

    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("@@@"):
            _flush()
            parts = line[3:].split("|", 3)
            if len(parts) < 4:
                continue
            current = {
                "sha": parts[0],
                "short_sha": parts[1],
                "committed_at": parts[2],
                "subject": parts[3],
                "touched_nodes": [],
                "changed_files": [],
                "files_changed": 0,
                "insertions": 0,
                "deletions": 0,
            }
            continue
        if current is None:
            continue
        cols = raw_line.split("\t")
        if len(cols) < 3:
            continue
        ins_raw, del_raw, path_raw = cols[0].strip(), cols[1].strip(), cols[2].strip()
        current["files_changed"] += 1
        ins_n = int(ins_raw) if ins_raw.isdigit() else 0
        del_n = int(del_raw) if del_raw.isdigit() else 0
        current["insertions"] += ins_n
        current["deletions"] += del_n
        # Handle rename notation like `a/{old => new}/file.py`
        clean_path = re.sub(r"\{[^}]*=>\s*([^}]*)\}", r"\1", path_raw).replace("//", "/")
        dom = _match_repo_file_domain(clean_path)
        current_files.append(
            {
                "path": clean_path,
                "basename": Path(clean_path).name,
                "insertions": ins_n,
                "deletions": del_n,
                "node_id": dom,
            }
        )
        if dom and dom not in touched_order:
            touched_order.append(dom)

    _flush()

    # Prefer commits touching mapped RWB modules; backfill with other non-empty commits if fewer than limit
    remaining = max(0, clamped - len(results))
    mapped = [c for c in parsed_commits if c["touched_nodes"]]
    unmapped = [c for c in parsed_commits if not c["touched_nodes"]]
    selected = mapped[:remaining]
    if len(selected) < remaining:
        selected.extend(unmapped[: remaining - len(selected)])
    results.extend(selected)
    return {"commits": results[:clamped]}


def build_architecture_code_peek(
    app: Any,
    rel_path: str,
    node_id: str | None = None,
) -> dict[str, Any]:
    """Safely peek symbols, sanitized first 55 lines, and recent node logs inside app/research_web/."""
    raw = str(rel_path or "").strip()
    if not raw or "\x00" in raw or "\\" in raw or raw.startswith("/") or Path(raw).is_absolute():
        raise HTTPException(status_code=400, detail="非法源码路径")

    parts = [p for p in raw.split("/") if p]
    if any(p == ".." for p in parts):
        raise HTTPException(status_code=400, detail="禁止目录穿越路径")

    low_raw = raw.lower()
    if any(tok in low_raw for tok in _CODE_PEEK_FORBIDDEN_TOKENS):
        raise HTTPException(status_code=403, detail="禁止读取敏感或非源码文件")

    allowed_root = (_REPO_ROOT / "app" / "research_web").resolve()
    normalized = (
        raw.removeprefix("app/research_web/") if raw.startswith("app/research_web/") else raw
    )
    candidate = (allowed_root / normalized).resolve()

    if not candidate.is_relative_to(allowed_root):
        raise HTTPException(status_code=403, detail="路径越界，已拒绝访问")
    if candidate.suffix.lower() not in _CODE_PEEK_ALLOWED_EXTS:
        raise HTTPException(status_code=403, detail="不支持的文件扩展名")
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="未找到指定源码文件")

    try:
        text = candidate.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        log.warning("architecture_code_peek_read_failed", error_type=type(exc).__name__)
        raise HTTPException(status_code=500, detail="读取源码失败") from exc

    lines = text.splitlines()
    total_lines = len(lines)
    preview_lines = [_INLINE_SECRET_RE.sub(r"\1***\3", ln) for ln in lines[:55]]
    preview_text = "\n".join(preview_lines)

    symbols: list[dict[str, Any]] = []
    ext = candidate.suffix.lower()
    if ext == ".py":
        try:
            tree = ast.parse(text, filename=candidate.name)
            public_syms: list[dict[str, Any]] = []
            private_syms: list[dict[str, Any]] = []
            for node in getattr(tree, "body", ()):
                if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    kind = (
                        "class"
                        if isinstance(node, ast.ClassDef)
                        else ("async_fn" if isinstance(node, ast.AsyncFunctionDef) else "fn")
                    )
                    doc = ast.get_docstring(node) or ""
                    summary_txt = doc.splitlines()[0].strip()[:80] if doc else ""
                    if not summary_txt and isinstance(
                        node, (ast.FunctionDef, ast.AsyncFunctionDef)
                    ):
                        arg_names = [a.arg for a in node.args.args if a.arg != "self"][:4]
                        if arg_names:
                            summary_txt = f"({', '.join(arg_names)})"
                    entry = {
                        "name": node.name,
                        "kind": kind,
                        "lineno": int(node.lineno),
                        "summary": summary_txt,
                    }
                    if node.name.startswith("_"):
                        private_syms.append(entry)
                    else:
                        public_syms.append(entry)
            symbols = (public_syms + private_syms)[:24]
        except SyntaxError:
            symbols = []
    elif ext in {".ts", ".tsx", ".mjs"}:
        for idx, ln in enumerate(lines, start=1):
            m = _TS_EXPORT_SYMBOL_RE.match(ln)
            if m:
                symbols.append(
                    {
                        "name": m.group(2),
                        "kind": m.group(1),
                        "lineno": idx,
                        "summary": ln.strip()[:80],
                    }
                )
                if len(symbols) >= 24:
                    break
    elif ext == ".css":
        seen_sel: set[str] = set()
        for idx, ln in enumerate(lines, start=1):
            m = _CSS_SELECTOR_RE.match(ln)
            if m and m.group(1) not in seen_sel:
                seen_sel.add(m.group(1))
                symbols.append(
                    {
                        "name": m.group(1),
                        "kind": "selector",
                        "lineno": idx,
                        "summary": ln.strip()[:80],
                    }
                )
                if len(symbols) >= 16:
                    break

    canonical_rel = f"app/research_web/{candidate.relative_to(allowed_root).as_posix()}"
    effective_node = str(node_id or "").strip() or _match_repo_file_domain(canonical_rel)
    node_short_map = {spec.id: spec.short_title for spec in DOMAIN_SPECS}

    recent_logs: list[dict[str, str]] = []
    for ev in get_flow_event_bus(app).recent(limit=40):
        ev_node = str(ev.get("node_id") or "")
        if (
            effective_node
            and ev_node != effective_node
            and str(ev.get("target_node_id") or "") != effective_node
        ):
            continue
        cn_label, cn_detail = _translate_http_bus_event(ev, node_short_map)
        raw_tone = str(ev.get("tone") or "info")
        recent_logs.append(
            {
                "at": str(ev.get("at") or ""),
                "label": cn_label,
                "detail": cn_detail,
                "tone": (
                    raw_tone if raw_tone in {"success", "warning", "danger", "info"} else "info"
                ),
            }
        )
        if len(recent_logs) >= 5:
            break

    return {
        "path": canonical_rel,
        "total_lines": total_lines,
        "symbols": symbols,
        "preview": preview_text,
        "recent_logs": recent_logs,
    }


def _make_brief_item(
    *,
    item_id: str,
    title: str,
    detail: str,
    node_id: str,
    href: str,
    severity: str = "info",
    status: str = "active",
    at: str | None = None,
    quick_action: dict[str, str] | None = None,
) -> dict[str, Any]:
    sev = severity if severity in {"info", "success", "warning", "danger"} else "info"
    item: dict[str, Any] = {
        "id": item_id,
        "title": title,
        "detail": detail,
        "node_id": node_id,
        "href": href,
        "severity": sev,
        "status": status,
        "at": at or datetime.now(UTC).isoformat(),
    }
    if quick_action is not None:
        item["quick_action"] = quick_action
    return item


def _collect_live_runtime(app: Any) -> dict[str, Any]:
    """Safely inspect in-process runtime state without mutating or touching secrets."""
    research = getattr(getattr(app, "state", None), "research", None)
    runtime_info: dict[str, Any] = {
        "node_metrics": defaultdict(list),
        "node_status_hints": {},
        "active_nodes": set(),
        "recent_events": [],
        "witness_flags": {},
        "brief_data": {
            "doing": [],
            "tasks": [],
            "issues": [],
            "blockers": [],
            "outputs": [],
            "freshness": [],
            "activity_ticks": [],
            "rsi_friction_rate": None,
            "rsi_probed": False,
            "commercial_sources": [],
            "public_sources_total": 0,
            "public_sources_callable": 0,
            "public_sources_failing": 0,
            "harness_summary": None,
            "pit_status": None,
        },
        "summary_counters": {
            "data_sources_callable": 0,
            "data_sources_total": 0,
            "data_sources_failing": 0,
            "data_sources_core_failing": 0,
            "data_sources_optional_degraded": 0,
            "sessions_running": 0,
            "sessions_total": 0,
            "workflows_running": 0,
            "workflows_awaiting_review": 0,
            "workflows_blocked": 0,
            "workflows_total": 0,
            "automation_events_total": 0,
            "automation_events_failed": 0,
            "rsi_pending_proposals": 0,
            "rsi_active_rules": 0,
        },
    }
    if research is None:
        return runtime_info

    counters = runtime_info["summary_counters"]
    node_metrics: dict[str, list[dict[str, str]]] = runtime_info["node_metrics"]
    status_hints: dict[str, str] = runtime_info["node_status_hints"]
    active_nodes: set[str] = runtime_info["active_nodes"]
    recent_events: list[dict[str, Any]] = runtime_info["recent_events"]
    witness_flags: dict[str, bool] = runtime_info["witness_flags"]
    brief_data: dict[str, Any] = runtime_info["brief_data"]
    doing_items: list[dict[str, Any]] = brief_data["doing"]
    task_items: list[dict[str, Any]] = brief_data["tasks"]
    issue_items: list[dict[str, Any]] = brief_data["issues"]
    blocker_items: list[dict[str, Any]] = brief_data["blockers"]
    output_items: list[dict[str, Any]] = brief_data["outputs"]
    activity_ticks: list[dict[str, Any]] = brief_data["activity_ticks"]

    # 1. DataHub catalog readiness & worker activity
    try:
        from .datahub.worker_activity import active_futures

        futures = active_futures()
        if bool(futures):
            active_nodes.add("datahub")
            witness_flags["datahub_workers"] = True
            worker_n = len(futures) if hasattr(futures, "__len__") else 1
            doing_items.append(
                _make_brief_item(
                    item_id="doing-datahub-workers",
                    title="DataHub 后台数据拉取中",
                    detail=f"{worker_n} 项并发拉取在途",
                    node_id="datahub",
                    href="#/settings/data",
                    severity="success",
                    status="running",
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_worker_activity_skipped", error_type=type(exc).__name__)

    try:
        dh_tasks = getattr(getattr(research, "datahub", None), "tasks", None)
        if isinstance(dh_tasks, dict):
            running_dh = [
                k
                for k, t in dh_tasks.items()
                if callable(getattr(t, "done", None)) and not t.done()
            ]
            if running_dh:
                active_nodes.add("datahub")
                witness_flags["datahub_tasks"] = True
                doing_items.append(
                    _make_brief_item(
                        item_id="doing-datahub-tasks",
                        title=f"DataHub 后台同步 ({len(running_dh)})",
                        detail=_format_active_task_detail(running_dh, domain_fallback="后台同步"),
                        node_id="datahub",
                        href="#/settings/data",
                        severity="success",
                        status="running",
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_datahub_tasks_skipped", error_type=type(exc).__name__)

    core_failing_by_cat: dict[str, list[dict[str, str]]] = defaultdict(list)
    optional_degraded_sources: list[dict[str, str]] = []
    optional_degraded_tokens = (
        "blocked_dependency",
        "missing_dependency",
        "unconfigured",
        "missing_credential",
        "stale",
        "disabled",
        "not_allowed",
    )
    try:
        datahub = getattr(research, "datahub", None)
        catalog = None
        if datahub is not None:
            if hasattr(datahub, "catalog_summary"):
                catalog = datahub.catalog_summary()
            elif hasattr(datahub, "admission_catalog"):
                catalog = datahub.admission_catalog()
            elif hasattr(datahub, "catalog"):
                catalog = datahub.catalog()
        if isinstance(catalog, dict):
            sources = catalog.get("sources")
            if isinstance(sources, list):
                total = len(sources)
                callable_n = 0
                failing_n = 0
                core_failing_n = 0
                optional_degraded_n = 0
                commercial_kw = (
                    "wind",
                    "tinysoft",
                    "cjpy",
                    "ifind",
                    "gj",
                    "mysql",
                    "quant",
                    "gsdatabase",
                    "alphadesk",
                )
                mcp_kw = (
                    "mcp",
                    "fed",
                    "news",
                    "cls",
                    "cnstock",
                    "intel",
                    "rss",
                    "wgc",
                    "kapsarc",
                    "bea",
                )
                for src in sources:
                    if not isinstance(src, dict):
                        continue
                    sid = str(src.get("id") or "unknown")
                    sid_low = sid.lower()
                    sname = str(src.get("name") or sid)
                    rd = src.get("readiness") if isinstance(src.get("readiness"), dict) else {}
                    is_callable = bool(rd.get("callable"))
                    is_configured = bool(rd.get("configured"))
                    is_allowed = bool(rd.get("allowed", True))
                    failure_code = str(rd.get("failure_code") or "")
                    health = str(rd.get("health") or "")
                    is_failing = bool(
                        is_configured
                        and is_allowed
                        and (failure_code or health in {"error", "unhealthy", "failed"})
                    )
                    if is_callable:
                        callable_n += 1

                    is_commercial = any(k in sid_low for k in commercial_kw)
                    is_mcp_macro = (not is_commercial) and any(k in sid_low for k in mcp_kw)
                    is_explicit_core = bool(
                        is_commercial
                        or src.get("core") is True
                        or rd.get("required") is True
                        or rd.get("tier") == "core"
                    )
                    if is_commercial:
                        cat_name = "商业终端与机构源"
                        brief_data["commercial_sources"].append(
                            {
                                "id": sid,
                                "name": sname,
                                "callable": is_callable,
                                "configured": is_configured,
                                "failing": is_failing,
                                "failure_code": failure_code or health,
                            }
                        )
                    else:
                        cat_name = "MCP 与宏观资讯源" if is_mcp_macro else "公开行情源"
                        brief_data["public_sources_total"] += 1
                        if is_callable:
                            brief_data["public_sources_callable"] += 1
                        if is_failing:
                            brief_data["public_sources_failing"] += 1

                    if is_failing:
                        failing_n += 1
                        reason = failure_code or health or "不可用"
                        reason_low = reason.lower()
                        checked_at = _iso_from_epoch(rd.get("last_checked_at"))
                        is_optional_reason = any(
                            tok in reason_low for tok in optional_degraded_tokens
                        )
                        is_core_failure = (
                            is_explicit_core and is_configured and not is_optional_reason
                        )
                        src_entry = {"id": sid, "name": sname, "reason": reason, "at": checked_at}
                        if is_core_failure:
                            core_failing_n += 1
                            core_failing_by_cat[cat_name].append(src_entry)
                        else:
                            optional_degraded_n += 1
                            optional_degraded_sources.append(src_entry)
                        recent_events.append(
                            {
                                "id": f"src-err-{sid}",
                                "node_id": "datahub",
                                "target_node_id": "dq_governance",
                                "kind": "data_error",
                                "tone": "danger" if is_core_failure else "warning",
                                "title": f"数据源异常：{sname}",
                                "detail": reason,
                                "at": checked_at,
                            }
                        )
                counters["data_sources_total"] = total
                counters["data_sources_callable"] = callable_n
                counters["data_sources_failing"] = failing_n
                counters["data_sources_core_failing"] = core_failing_n
                counters["data_sources_optional_degraded"] = optional_degraded_n
                node_metrics["datahub"].append(
                    {
                        "label": "可用源",
                        "value": f"{callable_n}/{total}",
                        "tone": "success" if core_failing_n == 0 else "warning",
                    }
                )
                if core_failing_n > 0:
                    node_metrics["datahub"].append(
                        {"label": "核心异常", "value": str(core_failing_n), "tone": "danger"}
                    )
                    status_hints["datahub"] = "warning"
                    status_hints["dq_governance"] = "warning"
                    node_metrics["dq_governance"].append(
                        {"label": "核心异常", "value": str(core_failing_n), "tone": "danger"}
                    )
                    node_metrics["dq_governance"].append(
                        {"label": "在线", "value": f"{callable_n}/{total}", "tone": "warning"}
                    )
                    if core_failing_n <= 6:
                        for cat_items in core_failing_by_cat.values():
                            for fsrc in cat_items:
                                reason_cn = _translate_failure_reason(fsrc["reason"])
                                issue_items.append(
                                    _make_brief_item(
                                        item_id=f"issue-src-{fsrc['id']}",
                                        title=f"{_shorten_source_name(fsrc['name'])}异常",
                                        detail=f"{reason_cn} · 核心异常 {core_failing_n}/{total}",
                                        node_id="datahub",
                                        href="#/settings/data",
                                        severity="danger",
                                        status="error",
                                        at=fsrc["at"],
                                        quick_action={"kind": "probe_datahub", "label": "立即复测"},
                                    )
                                )
                    else:
                        for cat_name, cat_items in sorted(
                            core_failing_by_cat.items(), key=lambda kv: -len(kv[1])
                        ):
                            sample = " · ".join(
                                _format_compact_source_tag(it["name"], it["reason"])
                                for it in cat_items[:2]
                            )
                            suffix = f"等 {len(cat_items)} 项" if len(cat_items) > 2 else ""
                            issue_items.append(
                                _make_brief_item(
                                    item_id=f"issue-src-cat-{hashlib.sha1(cat_name.encode('utf-8')).hexdigest()[:8]}",
                                    title=f"{cat_name}异常 ({len(cat_items)}/{core_failing_n})",
                                    detail=f"{sample}{suffix}",
                                    node_id="datahub",
                                    href="#/settings/data",
                                    severity="danger",
                                    status="error",
                                    at=cat_items[0]["at"],
                                    quick_action={"kind": "probe_datahub", "label": "立即复测"},
                                )
                            )
                elif total > 0:
                    node_metrics["dq_governance"].append(
                        {"label": "在线", "value": f"{callable_n}/{total}", "tone": "success"}
                    )
                    if optional_degraded_n > 0:
                        node_metrics["datahub"].append(
                            {
                                "label": "可选待配",
                                "value": str(optional_degraded_n),
                                "tone": "neutral",
                            }
                        )
                        node_metrics["dq_governance"].append(
                            {
                                "label": "可选待配",
                                "value": str(optional_degraded_n),
                                "tone": "neutral",
                            }
                        )

                # Collapse all optional/unconfigured/missing-dependency degraded sources into ONE calm info entry
                if optional_degraded_n > 0:
                    sample = " · ".join(
                        _format_compact_source_tag(it["name"], it["reason"])
                        for it in optional_degraded_sources[:2]
                    )
                    suffix = "等" if optional_degraded_n > 2 else ""
                    issue_items.append(
                        _make_brief_item(
                            item_id="issue-src-optional-degraded",
                            title=f"可选数据源待补齐 ({optional_degraded_n})",
                            detail=f"{sample}{suffix}",
                            node_id="datahub",
                            href="#/settings/data",
                            severity="info",
                            status="optional",
                            at=optional_degraded_sources[0]["at"],
                            quick_action={"kind": "probe_datahub", "label": "立即复测"},
                        )
                    )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_datahub_probe_skipped", error_type=type(exc).__name__)

    # 2. Store-backed sessions, automation events, pending tasks/approvals/questions/source_requests
    pending_approvals_n = 0
    pending_questions_n = 0
    pending_source_reqs_n = 0
    store_data = getattr(getattr(research, "store", None), "data", None)
    if isinstance(store_data, dict):
        # Sessions
        sessions = store_data.get("sessions")
        if isinstance(sessions, dict):
            counters["sessions_total"] = len(sessions)
            running_s = 0
            recent_sess: list[tuple[float, dict[str, Any]]] = []
            completed_sess: list[tuple[float, dict[str, Any]]] = []
            failed_sess: list[tuple[float, dict[str, Any]]] = []
            for sid, row in sessions.items():
                if not isinstance(row, dict):
                    continue
                st = str(row.get("status") or "").lower()
                updated = float(row.get("updated_at") or row.get("created_at") or 0)
                enriched = {"id": sid, **row}
                recent_sess.append((updated, enriched))
                if st in {"running", "streaming", "in_progress"}:
                    running_s += 1
                    title_txt = str(row.get("title") or "深度研究会话")[:40]
                    ts_iso = _iso_from_epoch(updated)
                    item = _make_brief_item(
                        item_id=f"doing-sess-{sid}",
                        title=f"FinGPT 推理：{title_txt}",
                        detail=f"FinGPT · {_translate_status_text(st)}",
                        node_id="fingpt",
                        href="#/fingpt?view=ask",
                        severity="success",
                        status=st,
                        at=ts_iso,
                    )
                    doing_items.append(item)
                    task_items.append({**item, "id": f"task-sess-{sid}"})
                elif st == "pending":
                    title_txt = str(row.get("title") or "深度研究会话")[:40]
                    task_items.append(
                        _make_brief_item(
                            item_id=f"task-sess-{sid}",
                            title=f"FinGPT 排队：{title_txt}",
                            detail="等待调度执行",
                            node_id="fingpt",
                            href="#/fingpt?view=ask",
                            severity="info",
                            status="pending",
                            at=_iso_from_epoch(updated),
                        )
                    )
                elif st in {"completed", "succeeded"}:
                    completed_sess.append((updated, enriched))
                elif st in {"failed", "error"}:
                    failed_sess.append((updated, enriched))

            counters["sessions_running"] = running_s
            if running_s > 0:
                active_nodes.add("fingpt")
                status_hints["fingpt"] = "active"
            node_metrics["fingpt"].append(
                {
                    "label": "活跃会话",
                    "value": str(running_s),
                    "tone": "success" if running_s > 0 else "neutral",
                }
            )
            node_metrics["fingpt"].append(
                {"label": "累计会话", "value": str(len(sessions)), "tone": "neutral"}
            )
            now_epoch = time.time()
            trivial_titles = {"你好", "hi", "hello", "test", "测试", "ping"}
            real_failed_sess: list[tuple[float, dict[str, Any]]] = []
            for ts_val, row in sorted(failed_sess, key=lambda x: -x[0]):
                raw_title = str(row.get("title") or "").strip()
                sec_ts = ts_val / 1000.0 if ts_val > 10_000_000_000 else ts_val
                is_stale = sec_ts > 0 and (now_epoch - sec_ts) > 7200.0
                is_trivial = (
                    len(raw_title) <= 2 or raw_title.lower() in trivial_titles
                ) and is_stale
                if is_trivial:
                    continue
                real_failed_sess.append((ts_val, row))
            for _ts, row in real_failed_sess[:3]:
                sid = str(row.get("id") or "")
                issue_items.append(
                    _make_brief_item(
                        item_id=f"issue-sess-{sid}",
                        title=_compact_session_issue_title(row.get("title")),
                        detail=_clean_error_detail(row.get("error"), fallback="会话推理中断"),
                        node_id="fingpt",
                        href="#/fingpt?view=ask",
                        severity="danger",
                        status="failed",
                        at=_iso_from_epoch(row.get("updated_at") or row.get("created_at")),
                        quick_action={"kind": "ask_fingpt", "label": "在 FinGPT 排查"},
                    )
                )
            for _ts, row in sorted(completed_sess, key=lambda x: -x[0])[:4]:
                sid = str(row.get("id") or "")
                output_items.append(
                    _make_brief_item(
                        item_id=f"output-sess-{sid}",
                        title=f"研究会话完成：{str(row.get('title') or '未命名会话')[:36]}",
                        detail="FinGPT 已产出研究结论",
                        node_id="fingpt",
                        href="#/fingpt?view=ask",
                        severity="success",
                        status="completed",
                        at=_iso_from_epoch(row.get("updated_at") or row.get("created_at")),
                    )
                )
            for _ts, row in sorted(recent_sess, key=lambda x: -x[0])[:4]:
                st = str(row.get("status") or "idle").lower()
                tone = (
                    "danger"
                    if st in {"failed", "error"}
                    else "success" if st in {"running", "completed", "succeeded"} else "neutral"
                )
                recent_events.append(
                    {
                        "id": f"sess-{row.get('id', '')}",
                        "node_id": "fingpt",
                        "target_node_id": "logic_os",
                        "kind": "session",
                        "tone": tone,
                        "title": f"FinGPT 会话：{str(row.get('title') or row.get('id') or '未命名')[:36]}",
                        "detail": f"状态 {st}",
                        "at": _iso_from_epoch(row.get("updated_at") or row.get("created_at")),
                    }
                )

        # Automation events
        auto_events = store_data.get("automation_events")
        if isinstance(auto_events, list):
            counters["automation_events_total"] = len(auto_events)
            failed_ev = 0
            blocked_ev = 0
            running_ev = 0
            completed_auto: list[dict[str, Any]] = []
            for ev in auto_events[-16:]:
                if not isinstance(ev, dict):
                    continue
                ev_id = str(ev.get("id") or "")[:12]
                subs = ev.get("subscriptions") if isinstance(ev.get("subscriptions"), dict) else {}
                statuses = [
                    str(item.get("status") or "").lower()
                    for item in subs.values()
                    if isinstance(item, dict)
                ]
                is_blocked = bool(ev.get("blocked"))
                is_failed = "failed" in statuses or "error" in statuses
                is_running = "running" in statuses
                is_pending = (not is_running) and ("pending" in statuses)
                is_done = (
                    bool(statuses)
                    and all(s in {"completed", "succeeded", "delivered"} for s in statuses)
                    and not is_blocked
                )
                ev_at = _iso_from_epoch(ev.get("created_at"))
                kind_cn = _translate_automation_kind(ev.get("kind"))
                ev_title = f"自动化事件：{kind_cn}"
                if is_blocked:
                    blocked_ev += 1
                    blocker_items.append(
                        _make_brief_item(
                            item_id=f"blocker-auto-{ev_id}",
                            title=f"调度拦截：{kind_cn}",
                            detail=_clean_error_detail(
                                ev.get("blocked"), fallback="门控拦截等待放行"
                            ),
                            node_id="automation_gate",
                            href="#/settings/operations",
                            severity="danger",
                            status="blocked",
                            at=ev_at,
                            quick_action={"kind": "open_route", "label": "查看调度门"},
                        )
                    )
                if is_failed:
                    failed_ev += 1
                    issue_items.append(
                        _make_brief_item(
                            item_id=f"issue-auto-{ev_id}",
                            title=f"调度执行失败：{kind_cn}",
                            detail="订阅执行失败，待排查",
                            node_id="automation_gate",
                            href="#/settings/operations",
                            severity="danger",
                            status="failed",
                            at=ev_at,
                            quick_action={"kind": "open_route", "label": "查看调度门"},
                        )
                    )
                if is_running:
                    running_ev += 1
                    item = _make_brief_item(
                        item_id=f"doing-auto-{ev_id}",
                        title=f"调度执行：{kind_cn}",
                        detail="自动化订阅运行中",
                        node_id="automation_gate",
                        href="#/settings/operations",
                        severity="info",
                        status="running",
                        at=ev_at,
                    )
                    doing_items.append(item)
                    task_items.append({**item, "id": f"task-auto-{ev_id}"})
                elif is_pending:
                    task_items.append(
                        _make_brief_item(
                            item_id=f"task-auto-{ev_id}",
                            title=f"待执行调度：{kind_cn}",
                            detail="等待触发执行",
                            node_id="automation_gate",
                            href="#/settings/operations",
                            severity="info",
                            status="pending",
                            at=ev_at,
                        )
                    )
                elif is_done:
                    completed_auto.append(
                        _make_brief_item(
                            item_id=f"output-auto-{ev_id}",
                            title=f"自动化交付：{kind_cn}",
                            detail=f"已完成 {len(statuses)} 项订阅",
                            node_id="delivery",
                            href="#/delivery",
                            severity="success",
                            status="completed",
                            at=ev_at,
                        )
                    )
                tone = (
                    "danger"
                    if (is_failed or is_blocked)
                    else "warning" if is_running else "success"
                )
                recent_events.append(
                    {
                        "id": f"auto-{ev_id}",
                        "node_id": "automation_gate",
                        "target_node_id": (
                            "reports" if ev.get("kind") == "research_update" else "logic_os"
                        ),
                        "kind": "automation",
                        "tone": tone,
                        "title": ev_title,
                        "detail": str(
                            ev.get("blocked") or (", ".join(statuses) if statuses else "已记录")
                        ),
                        "at": ev_at,
                    }
                )
                activity_ticks.append(
                    {
                        "id": f"tick-auto-{ev_id}",
                        "at": ev_at,
                        "node_id": "automation_gate",
                        "label": f"调度 · {kind_cn}",
                        "tone": (
                            tone if tone in {"success", "warning", "danger", "info"} else "info"
                        ),
                        "duration_ms": None,
                        "hops": ["fingpt", "automation_gate", "reports"],
                    }
                )
            output_items.extend(completed_auto[-4:][::-1])
            counters["automation_events_failed"] = failed_ev + blocked_ev
            if running_ev > 0:
                active_nodes.add("automation_gate")
                status_hints["automation_gate"] = "active"
            elif blocked_ev > 0:
                status_hints["automation_gate"] = "blocked"
            elif failed_ev > 0:
                status_hints["automation_gate"] = "warning"
            if failed_ev + blocked_ev > 0:
                node_metrics["automation_gate"].append(
                    {"label": "失败/阻塞", "value": str(failed_ev + blocked_ev), "tone": "danger"}
                )
            elif running_ev > 0:
                node_metrics["automation_gate"].append(
                    {"label": "执行中", "value": str(running_ev), "tone": "success"}
                )
            node_metrics["automation_gate"].append(
                {
                    "label": "事件队列",
                    "value": str(len(auto_events)),
                    "tone": "neutral",
                }
            )

        # Asset history jobs in store_data (only genuinely running jobs go into `doing`)
        hist_jobs = store_data.get("asset_history_jobs")
        if isinstance(hist_jobs, dict):
            active_hj = [
                (jid, jrow)
                for jid, jrow in hist_jobs.items()
                if isinstance(jrow, dict)
                and str(jrow.get("status") or "").lower() in {"running", "in_progress"}
            ]
            if active_hj:
                active_nodes.add("assets")
                witness_flags["history_jobs"] = True
                doing_items.append(
                    _make_brief_item(
                        item_id="doing-history-jobs",
                        title=f"资产历史行情补拉 ({len(active_hj)})",
                        detail=_format_active_task_detail(
                            [j[0] for j in active_hj], domain_fallback="历史补拉"
                        ),
                        node_id="assets",
                        href="#/assets",
                        severity="success",
                        status="running",
                    )
                )

        # Pending research tasks / project tasks in store_data
        for tkey in ("tasks", "research_tasks", "project_tasks"):
            raw_tasks = store_data.get(tkey)
            rows = (
                list(raw_tasks.values())
                if isinstance(raw_tasks, dict)
                else (raw_tasks if isinstance(raw_tasks, list) else [])
            )
            for idx, trow in enumerate(rows[:10]):
                if not isinstance(trow, dict):
                    continue
                tst = str(trow.get("status") or "pending").lower()
                if tst in {"completed", "succeeded", "done", "cancelled", "closed"}:
                    continue
                tid = str(trow.get("id") or f"{tkey}-{idx}")
                task_items.append(
                    _make_brief_item(
                        item_id=f"task-{tkey}-{tid}",
                        title=f"研究任务：{str(trow.get('title') or trow.get('name') or '待执行任务')[:38]}",
                        detail=f"任务队列 · {_translate_status_text(tst)}",
                        node_id="automation_gate",
                        href="#/settings/operations",
                        severity="info",
                        status=tst,
                        at=_iso_from_epoch(trow.get("updated_at") or trow.get("created_at")),
                    )
                )

        # Pending approvals / questions / source_requests stored in store_data
        for pkey, p_label, p_node, p_href in (
            ("approvals", "待人工审批", "automation_gate", "#/settings/operations"),
            ("questions", "待人工答复", "automation_gate", "#/fingpt?view=ask"),
            ("source_requests", "数据源接入请求", "dq_governance", "#/settings/data"),
        ):
            raw_pending = store_data.get(pkey)
            rows = (
                list(raw_pending.values())
                if isinstance(raw_pending, dict)
                else (raw_pending if isinstance(raw_pending, list) else [])
            )
            for idx, prow in enumerate(rows[:8]):
                if not isinstance(prow, dict):
                    continue
                pst = str(prow.get("status") or "pending").lower()
                if pst in {"approved", "rejected", "resolved", "completed", "cancelled", "closed"}:
                    continue
                pid = str(prow.get("id") or f"{pkey}-{idx}")
                title_txt = str(
                    prow.get("title") or prow.get("question") or prow.get("source") or pid
                )[:40]
                b_item = _make_brief_item(
                    item_id=f"blocker-{pkey}-{pid}",
                    title=f"{p_label}：{title_txt}",
                    detail=_clean_error_detail(
                        prow.get("detail") or prow.get("reason"), fallback="等待人工处理"
                    ),
                    node_id=p_node,
                    href=p_href,
                    severity="warning",
                    status="pending",
                    at=_iso_from_epoch(prow.get("updated_at") or prow.get("created_at")),
                    quick_action={
                        "kind": "open_route",
                        "label": "立即答复" if pkey == "questions" else "立即审批",
                    },
                )
                blocker_items.append(b_item)
                task_items.append({**b_item, "id": f"task-{pkey}-{pid}"})
                if pkey == "approvals":
                    pending_approvals_n += 1
                elif pkey == "questions":
                    pending_questions_n += 1
                else:
                    pending_source_reqs_n += 1

    # Also check live in-memory research.approvals / research.questions / research.source_requests
    try:
        live_approvals = getattr(research, "approvals", None)
        if isinstance(live_approvals, dict):
            for aid, arow in list(live_approvals.items())[:8]:
                pending_approvals_n += 1
                detail_txt = (
                    str((arow or {}).get("tool") or (arow or {}).get("title") or aid)
                    if isinstance(arow, dict)
                    else str(aid)
                )
                b_item = _make_brief_item(
                    item_id=f"blocker-live-approval-{aid}",
                    title=f"待人工审批：{detail_txt[:36]}",
                    detail="运行中会话等待人工授权确认",
                    node_id="automation_gate",
                    href="#/fingpt?view=ask",
                    severity="warning",
                    status="pending_approval",
                    quick_action={"kind": "open_route", "label": "立即审批"},
                )
                blocker_items.append(b_item)
                task_items.append({**b_item, "id": f"task-live-approval-{aid}"})
        live_questions = getattr(research, "questions", None)
        if isinstance(live_questions, dict):
            for qid, qrow in list(live_questions.items())[:8]:
                pending_questions_n += 1
                q_detail = "等待用户回复以继续执行"
                if (
                    isinstance(qrow, dict)
                    and isinstance(qrow.get("questions"), list)
                    and qrow["questions"]
                ):
                    first_q = qrow["questions"][0]
                    if isinstance(first_q, dict) and first_q.get("question"):
                        q_detail = str(first_q["question"])[:60]
                b_item = _make_brief_item(
                    item_id=f"blocker-live-question-{qid}",
                    title=f"会话待答复：{str(qid)[:16]}",
                    detail=q_detail,
                    node_id="automation_gate",
                    href="#/fingpt?view=ask",
                    severity="warning",
                    status="awaiting_input",
                    quick_action={"kind": "open_route", "label": "立即答复"},
                )
                blocker_items.append(b_item)
                task_items.append({**b_item, "id": f"task-live-question-{qid}"})
        live_src_reqs = getattr(research, "source_requests", None)
        if isinstance(live_src_reqs, dict) and live_src_reqs:
            pending_source_reqs_n += len(live_src_reqs)
            doing_items.append(
                _make_brief_item(
                    item_id="doing-source-requests",
                    title=f"数据源请求处理中 ({len(live_src_reqs)})",
                    detail="存在在途的源读取异步请求",
                    node_id="datahub",
                    href="#/settings/data",
                    severity="info",
                    status="running",
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_live_approvals_skipped", error_type=type(exc).__name__)

    if pending_approvals_n + pending_questions_n > 0:
        if status_hints.get("automation_gate") not in {"active", "blocked"}:
            status_hints["automation_gate"] = "warning"
        node_metrics["automation_gate"].insert(
            0,
            {
                "label": "待审批",
                "value": str(pending_approvals_n + pending_questions_n),
                "tone": "warning",
            },
        )
    if pending_source_reqs_n > 0:
        if status_hints.get("dq_governance") != "blocked":
            status_hints["dq_governance"] = "warning"
        node_metrics["dq_governance"].insert(
            0,
            {"label": "待审批源", "value": str(pending_source_reqs_n), "tone": "warning"},
        )

    # 3. Report workflows (running / awaiting_review / blocked_data / completed)
    try:
        rw_mgr = getattr(research, "report_workflows", None)
        rw_catalog = getattr(rw_mgr, "catalog", None)
        rw_data = getattr(rw_catalog, "data", None)
        if isinstance(rw_data, dict):
            workflows = rw_data.get("workflows")
            runs = rw_data.get("runs")
            wf_count = len(workflows) if isinstance(workflows, dict) else 0
            counters["workflows_total"] = wf_count
            if wf_count > 0:
                scheduled_wf = sum(
                    1
                    for w in workflows.values()
                    if isinstance(w, dict) and (w.get("schedule") or w.get("enabled", True))
                )
                task_items.append(
                    _make_brief_item(
                        item_id="task-report-workflows-configured",
                        title=f"已配置报告工作流 ({wf_count})",
                        detail=f"其中 {scheduled_wf} 条启用/带周期计划，按期次触发研报生产",
                        node_id="reports",
                        href="#/reports",
                        severity="info",
                        status="scheduled",
                    )
                )
            running_wf = 0
            awaiting_wf = 0
            blocked_wf = 0
            if isinstance(runs, dict):
                recent_runs: list[tuple[float, dict[str, Any]]] = []
                completed_runs: list[tuple[float, dict[str, Any]]] = []
                for rid, rrow in runs.items():
                    if not isinstance(rrow, dict):
                        continue
                    rst = str(rrow.get("status") or "").lower()
                    ts = float(rrow.get("updated_at") or rrow.get("created_at") or 0)
                    enriched = {"id": rid, **rrow}
                    recent_runs.append((ts, enriched))
                    wf_id = str(rrow.get("workflow_id") or "")
                    period_txt = str(rrow.get("period_label") or "").strip()
                    wf_cn = _translate_workflow_name(
                        wf_id, workflows if isinstance(workflows, dict) else None, period_txt
                    )
                    wf_group_key = f"wf:{wf_id.lower() or wf_cn}"
                    at_iso = _iso_from_epoch(ts)
                    if rst in {"running", "dispatched", "generating"}:
                        running_wf += 1
                        d_item = _make_brief_item(
                            item_id=f"doing-run-{rid}",
                            title=f"{wf_cn}生成中",
                            detail=f"{period_txt} · 期次生成中" if period_txt else "期次生成中",
                            node_id="reports",
                            href="#/reports",
                            severity="success",
                            status=rst,
                            at=at_iso,
                        )
                        doing_items.append(d_item)
                        task_items.append({**d_item, "id": f"task-run-{rid}"})
                    elif rst == "queued":
                        task_items.append(
                            _make_brief_item(
                                item_id=f"task-run-{rid}",
                                title=f"{wf_cn}排队中",
                                detail=(
                                    f"{period_txt} · 等待调度产出" if period_txt else "等待调度产出"
                                ),
                                node_id="reports",
                                href="#/reports",
                                severity="info",
                                status="queued",
                                at=at_iso,
                            )
                        )
                    elif rst == "awaiting_review":
                        awaiting_wf += 1
                        b_item = _make_brief_item(
                            item_id=f"blocker-run-review-{rid}",
                            title=wf_cn,
                            detail=(
                                f"{period_txt} · 草稿待人工审阅" if period_txt else "草稿待人工审阅"
                            ),
                            node_id="reports",
                            href="#/reports",
                            severity="warning",
                            status="awaiting_review",
                            at=at_iso,
                            quick_action={"kind": "open_route", "label": "去定稿/审阅"},
                        )
                        b_item["_group_key"] = wf_group_key
                        blocker_items.append(b_item)
                        task_items.append({**b_item, "id": f"task-run-review-{rid}"})
                    elif rst == "blocked_data":
                        blocked_wf += 1
                        reason = _clean_error_detail(
                            rrow.get("blocked_reason") or rrow.get("error") or rrow.get("message"),
                            fallback="必需数据缺失",
                        )
                        b_item = _make_brief_item(
                            item_id=f"blocker-run-data-{rid}",
                            title=wf_cn,
                            detail=f"{period_txt} · {reason}" if period_txt else reason,
                            node_id="reports",
                            href="#/reports",
                            severity="danger",
                            status="blocked_data",
                            at=at_iso,
                            quick_action={"kind": "open_route", "label": "去定稿/补数"},
                        )
                        b_item["_group_key"] = wf_group_key
                        blocker_items.append(b_item)
                    elif rst in {"failed", "needs_attention"}:
                        blocked_wf += 1
                        reason = _clean_error_detail(
                            rrow.get("error") or rrow.get("message"),
                            fallback="执行失败",
                        )
                        issue_items.append(
                            _make_brief_item(
                                item_id=f"issue-run-{rid}",
                                title=f"{wf_cn}执行失败",
                                detail=f"{period_txt} · {reason}" if period_txt else reason,
                                node_id="reports",
                                href="#/reports",
                                severity="danger",
                                status=rst,
                                at=at_iso,
                                quick_action={"kind": "open_route", "label": "去排查期次"},
                            )
                        )
                    elif rst in {"completed", "published", "delivered", "ready"}:
                        completed_runs.append((ts, enriched))

                for _ts, rrow in sorted(completed_runs, key=lambda x: -x[0])[:5]:
                    rid = str(rrow.get("id") or "")
                    wf_id = str(rrow.get("workflow_id") or "")
                    period_txt = str(rrow.get("period_label") or "").strip()
                    wf_cn = _translate_workflow_name(
                        wf_id, workflows if isinstance(workflows, dict) else None, period_txt
                    )
                    output_items.append(
                        _make_brief_item(
                            item_id=f"output-run-{rid}",
                            title=f"{wf_cn}已产出",
                            detail=(
                                f"{period_txt} · {_translate_status_text(str(rrow.get('status') or 'completed'))}"
                                if period_txt
                                else _translate_status_text(str(rrow.get("status") or "completed"))
                            ),
                            node_id="reports",
                            href="#/reports",
                            severity="success",
                            status=str(rrow.get("status") or "completed"),
                            at=_iso_from_epoch(rrow.get("updated_at") or rrow.get("created_at")),
                        )
                    )
                for _ts, rrow in sorted(recent_runs, key=lambda x: -x[0])[:6]:
                    rst = str(rrow.get("status") or "unknown").lower()
                    tone = (
                        "danger"
                        if rst in {"blocked_data", "failed"}
                        else (
                            "warning"
                            if rst in {"awaiting_review", "needs_attention"}
                            else "success"
                        )
                    )
                    run_at = _iso_from_epoch(rrow.get("updated_at") or rrow.get("created_at"))
                    wf_cn_tick = _translate_workflow_name(
                        str(rrow.get("workflow_id") or ""),
                        workflows if isinstance(workflows, dict) else None,
                        str(rrow.get("period_label") or ""),
                    )
                    activity_ticks.append(
                        {
                            "id": f"tick-run-{rrow.get('id', '')}",
                            "at": run_at,
                            "node_id": "reports",
                            "label": f"{wf_cn_tick} · {_translate_status_text(rst)}",
                            "tone": tone,
                            "duration_ms": None,
                            "hops": ["datahub", "dq_governance", "strategy", "reports"],
                        }
                    )
                    if len(recent_events) < 28:
                        recent_events.append(
                            {
                                "id": f"run-{rrow.get('id', '')}",
                                "node_id": "reports",
                                "target_node_id": (
                                    "delivery" if rst == "completed" else "automation_gate"
                                ),
                                "kind": "report_run",
                                "tone": tone,
                                "title": f"报告期次：{rrow.get('period_label') or rrow.get('workflow_id') or 'run'}",
                                "detail": f"状态 {rst}",
                                "at": run_at,
                            }
                        )
            counters["workflows_running"] = running_wf
            counters["workflows_awaiting_review"] = awaiting_wf
            counters["workflows_blocked"] = blocked_wf
            if running_wf > 0:
                active_nodes.add("reports")
                status_hints["reports"] = "active"
                node_metrics["reports"].append(
                    {"label": "生成中", "value": str(running_wf), "tone": "success"}
                )
            elif blocked_wf > 0:
                status_hints["reports"] = "blocked"
            elif awaiting_wf > 0:
                status_hints["reports"] = "warning"
            if blocked_wf > 0:
                node_metrics["reports"].append(
                    {"label": "数据阻塞", "value": str(blocked_wf), "tone": "danger"}
                )
            if awaiting_wf > 0:
                node_metrics["reports"].append(
                    {"label": "待审阅", "value": str(awaiting_wf), "tone": "warning"}
                )
            node_metrics["reports"].append(
                {"label": "工作流", "value": str(wf_count), "tone": "neutral"}
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_reports_probe_skipped", error_type=type(exc).__name__)

    # 4. Activity witnesses (market, asset_tasks, local_data_sync) & DataHub RSI (zero cold I/O)
    try:
        market = getattr(research, "market", None)
        if market is not None and hasattr(market, "activity_witness"):
            mw = market.activity_witness()
            if isinstance(mw, dict) and mw.get("active") is True:
                active_nodes.add("market")
                status_hints["market"] = "active"
                witness_flags["market"] = True
                doing_items.append(
                    _make_brief_item(
                        item_id="doing-market-witness",
                        title="市场全景行情刷新中",
                        detail="Market 服务正在刷新三地指数与盘面广度快照",
                        node_id="market",
                        href="#/market",
                        severity="success",
                        status="running",
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_market_witness_skipped", error_type=type(exc).__name__)

    try:
        asset_ws = getattr(research, "asset_workspace", None)
        asset_tasks = getattr(asset_ws, "tasks", None)
        if isinstance(asset_tasks, dict):
            running_at = [
                k
                for k, t in asset_tasks.items()
                if callable(getattr(t, "done", None)) and not t.done()
            ]
            if running_at:
                active_nodes.add("assets")
                status_hints["assets"] = "active"
                witness_flags["asset_tasks"] = True
                doing_items.append(
                    _make_brief_item(
                        item_id="doing-asset-tasks",
                        title=f"资产终端同步 ({len(running_at)})",
                        detail=_format_active_task_detail(running_at, domain_fallback="行情同步"),
                        node_id="assets",
                        href="#/assets",
                        severity="success",
                        status="running",
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_asset_tasks_skipped", error_type=type(exc).__name__)

    try:
        local_sync = getattr(research, "local_sync", None)
        is_sync_active = bool(local_sync is not None and getattr(local_sync, "active", False))
        if not is_sync_active:
            from .local_store import sync_engine as _local_sync_engine

            if callable(getattr(_local_sync_engine, "is_local_sync_active", None)):
                is_sync_active = bool(_local_sync_engine.is_local_sync_active())
        if is_sync_active:
            active_nodes.add("local_store")
            status_hints["local_store"] = "active"
            witness_flags["local_data_sync"] = True
            doing_items.append(
                _make_brief_item(
                    item_id="doing-local-sync",
                    title="本地 PIT 研究湖增量同步中",
                    detail="WorkDisk PIT 湖正在后台同步日线/财务数据切片",
                    node_id="local_store",
                    href="#/settings/knowledge",
                    severity="success",
                    status="running",
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_local_sync_skipped", error_type=type(exc).__name__)

    try:
        rsi_svc = getattr(getattr(app, "state", None), "datahub_rsi_service", None)
        if rsi_svc is not None and hasattr(rsi_svc, "status"):
            rsi_status = rsi_svc.status()
            if isinstance(rsi_status, dict):
                pending_p = int(rsi_status.get("pending_proposals_count") or 0)
                active_r = int(rsi_status.get("active_rules_count") or 0)
                friction = float(rsi_status.get("friction_rate") or 0.0)
                counters["rsi_pending_proposals"] = pending_p
                counters["rsi_active_rules"] = active_r
                brief_data["rsi_friction_rate"] = friction
                brief_data["rsi_probed"] = True
                if pending_p > 0:
                    node_metrics["rsi_datahub"].append(
                        {"label": "待审提案", "value": str(pending_p), "tone": "warning"}
                    )
                    status_hints["rsi_datahub"] = "warning"
                    b_item = _make_brief_item(
                        item_id="blocker-rsi-datahub-proposals",
                        title=f"DataHub RSI 待审提案 ({pending_p})",
                        detail=f"当前摩擦率 {friction * 100:.1f}% · 已生效规则 {active_r} 条，待人工确认回写",
                        node_id="rsi_datahub",
                        href="#/settings/data",
                        severity="warning",
                        status="pending_approval",
                        quick_action={"kind": "open_route", "label": "去审阅提案"},
                    )
                    blocker_items.append(b_item)
                    task_items.append({**b_item, "id": "task-rsi-datahub-proposals"})
                if friction >= 0.1:
                    status_hints.setdefault("rsi_datahub", "warning")
                    issue_items.append(
                        _make_brief_item(
                            item_id="issue-rsi-datahub-friction",
                            title=f"DataHub 工具摩擦率偏高 ({friction * 100:.1f}%)",
                            detail=f"已超过 10% 告警阈值（生效规则 {active_r} 条 · 待审提案 {pending_p} 条）",
                            node_id="rsi_datahub",
                            href="#/settings/data",
                            severity="warning",
                            status="high_friction",
                            quick_action={"kind": "probe_datahub", "label": "立即复测"},
                        )
                    )
                elif active_r > 0:
                    task_items.append(
                        _make_brief_item(
                            item_id="task-rsi-datahub-rules",
                            title=f"DataHub RSI 运行中（{active_r} 条生效规则）",
                            detail=f"实时摩擦率 {friction * 100:.1f}% · 持续观测工具调用健康",
                            node_id="rsi_datahub",
                            href="#/settings/data",
                            severity="success",
                            status="active",
                        )
                    )
                node_metrics["rsi_datahub"].append(
                    {
                        "label": "摩擦率",
                        "value": f"{friction * 100:.1f}%",
                        "tone": "warning" if friction >= 0.1 else "success",
                    }
                )
                node_metrics["rsi_datahub"].append(
                    {
                        "label": "生效规则",
                        "value": str(active_r),
                        "tone": "success" if active_r > 0 else "neutral",
                    }
                )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_rsi_probe_skipped", error_type=type(exc).__name__)

    # 5. Fast in-memory External Harness & Local PIT presence hints (zero external process / DB scan)
    try:
        connected = getattr(research, "connected", None)
        default_model = getattr(research, "default_model", None)
        harness_reg = getattr(research, "harness_registry", None)
        reg_allowed = None
        if harness_reg is not None and callable(getattr(harness_reg, "is_allowed", None)):
            reg_allowed = bool(harness_reg.is_allowed())
        brief_data["harness_summary"] = {
            "connected": (
                sorted(str(x) for x in connected)
                if isinstance(connected, (set, list, tuple))
                else []
            ),
            "default_model": default_model if isinstance(default_model, dict) else None,
            "registry_initialized": harness_reg is not None,
            "registry_allowed": reg_allowed,
        }
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_harness_probe_skipped", error_type=type(exc).__name__)

    recent_events.sort(key=lambda item: str(item.get("at") or ""), reverse=True)
    runtime_info["recent_events"] = recent_events[:18]
    return runtime_info


def _iter_api_routes(routes: Any, prefix: str = ""):
    """Recursively yield (full_path, APIRoute) across flat routes and FastAPI _IncludedRouter wrappers."""
    for route in routes or ():
        if isinstance(route, APIRoute):
            full_path = f"{prefix}{route.path or ''}" if prefix else str(route.path or "")
            yield full_path, route
            continue
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            include_ctx = getattr(route, "include_context", None)
            inc_prefix = str(getattr(include_ctx, "prefix", "") or "")
            yield from _iter_api_routes(
                getattr(original_router, "routes", ()), f"{prefix}{inc_prefix}"
            )
            continue
        nested = getattr(route, "routes", None)
        if nested is not None:
            mount_path = str(getattr(route, "path", "") or "")
            yield from _iter_api_routes(nested, f"{prefix}{mount_path}")


def build_architecture_topology(app: Any) -> dict[str, Any]:
    """Assemble live code-derived + runtime-enriched architecture topology."""
    started = time.perf_counter()
    static_info = _scan_static_codebase()
    live_info = _collect_live_runtime(app)

    routes_by_domain: dict[str, list[dict[str, Any]]] = defaultdict(list)
    discovered_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    total_routes = 0

    for path, route in _iter_api_routes(getattr(app, "routes", ())):
        if not path.startswith(("/api/", "/mcp")):
            continue
        methods = sorted(m for m in (route.methods or set()) if m not in {"HEAD", "OPTIONS"})
        endpoint_mod = str(getattr(route.endpoint, "__module__", "") or "")
        route_entry = {
            "path": path,
            "methods": methods,
            "module": endpoint_mod,
            "name": str(route.name or ""),
        }
        total_routes += 1
        domain_id = _match_route_domain(path, endpoint_mod)
        if domain_id is not None:
            routes_by_domain[domain_id].append(route_entry)
        else:
            # Auto-discover unmapped route groups so newly AI-added modules never hide.
            parts = [p for p in path.split("/") if p]
            bucket = (
                parts[2]
                if len(parts) >= 3 and parts[0] == "api" and parts[1] == "research"
                else (parts[1] if len(parts) >= 2 else "misc")
            )
            discovered_buckets[bucket].append(route_entry)

    nodes: list[dict[str, Any]] = []
    node_ids: set[str] = set()

    for spec in DOMAIN_SPECS:
        node_routes = sorted(
            routes_by_domain.get(spec.id, []), key=lambda r: (r["path"], ",".join(r["methods"]))
        )
        py_files = static_info["files_by_domain"].get(spec.id, [])
        ui_files = static_info["ui_files_by_domain"].get(spec.id, [])
        status = live_info["node_status_hints"].get(spec.id)
        if not status:
            if spec.id in live_info["active_nodes"]:
                status = "active"
            elif node_routes or py_files:
                status = "ready"
            else:
                status = "idle"
        metrics = list(live_info["node_metrics"].get(spec.id, []))
        if not metrics:
            metrics = [
                {"label": "路由", "value": str(len(node_routes)), "tone": "neutral"},
                {"label": "源码", "value": f"{len(py_files)} 文件", "tone": "neutral"},
            ]
        nodes.append(
            {
                "id": spec.id,
                "stage": spec.stage,
                "title": spec.title,
                "short_title": spec.short_title,
                "icon": spec.icon,
                "href": spec.href,
                "summary": spec.summary,
                "automation_mode": spec.automation_mode,
                "status": status,
                "discovered": False,
                "route_count": len(node_routes),
                "routes": node_routes[:30],
                "file_count": len(py_files),
                "line_count": sum(int(f["lines"]) for f in py_files),
                "backend_files": py_files[:20],
                "frontend_files": ui_files[:12],
                "storage_targets": list(spec.storage_targets),
                "metrics": metrics[:3],
            }
        )
        node_ids.add(spec.id)

    # Append auto-discovered domains (unmapped routes added by future AI iterations).
    for bucket, bucket_routes in sorted(discovered_buckets.items()):
        disc_id = f"discovered_{bucket.replace('-', '_')}"
        nodes.append(
            {
                "id": disc_id,
                "stage": "apps",
                "title": f"自动发现域：{bucket}",
                "short_title": bucket,
                "icon": "code",
                "href": "#/settings/operations",
                "summary": "后端路由表自动发现的未归类接口域，便于审查 AI 新增模块是否符合预期架构。",
                "automation_mode": "hybrid",
                "status": "ready",
                "discovered": True,
                "route_count": len(bucket_routes),
                "routes": bucket_routes[:30],
                "file_count": len({r["module"] for r in bucket_routes if r["module"]}),
                "line_count": 0,
                "backend_files": [
                    {"path": mod.replace(".", "/") + ".py", "lines": 0}
                    for mod in sorted({r["module"] for r in bucket_routes if r["module"]})[:12]
                ],
                "frontend_files": [],
                "storage_targets": [],
                "metrics": [
                    {"label": "新发现路由", "value": str(len(bucket_routes)), "tone": "info"},
                ],
            }
        )
        node_ids.add(disc_id)

    # Merge canonical dataflow/RSI edges with live AST code_import edges.
    ast_edges: dict[tuple[str, str], int] = static_info["ast_edges"]
    edges: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str, str]] = set()
    active_nodes: set[str] = live_info["active_nodes"]

    for src, dst, kind, label in CANONICAL_EDGES:
        if src not in node_ids or dst not in node_ids:
            continue
        ast_weight = ast_edges.get((src, dst), 0) + ast_edges.get((dst, src), 0)
        is_active = src in active_nodes or dst in active_nodes
        edges.append(
            {
                "id": f"{src}__{dst}__{kind}",
                "source": src,
                "target": dst,
                "kind": kind,
                "channel": _classify_edge_channel(src, dst, kind),
                "label": label,
                "ast_imports": ast_weight,
                "verified_by_ast": ast_weight > 0,
                "active": is_active,
            }
        )
        seen_pairs.add((src, dst, kind))

    # Add strong pure AST import edges not already represented in CANONICAL_EDGES.
    canonical_directed = {(s, d) for s, d, _, _ in CANONICAL_EDGES}
    for (src, dst), weight in sorted(ast_edges.items(), key=lambda kv: (-kv[1], kv[0])):
        if src not in node_ids or dst not in node_ids:
            continue
        if (src, dst) in canonical_directed or (dst, src) in canonical_directed:
            continue
        if weight < 1:
            continue
        edges.append(
            {
                "id": f"{src}__{dst}__code_import",
                "source": src,
                "target": dst,
                "kind": "code_import",
                "channel": _classify_edge_channel(src, dst, "code_import"),
                "label": f"Python 模块导入 ({weight} 处)",
                "ast_imports": weight,
                "verified_by_ast": True,
                "active": src in active_nodes or dst in active_nodes,
            }
        )
        if len(edges) >= 72:
            break

    auto_count = sum(1 for n in nodes if n["automation_mode"] == "auto")
    hybrid_count = sum(1 for n in nodes if n["automation_mode"] == "hybrid")
    manual_count = sum(1 for n in nodes if n["automation_mode"] == "manual_gate")
    auto_ratio = round(((auto_count + 0.5 * hybrid_count) / max(len(nodes), 1)) * 100)

    # Structural fingerprint for real-time Architecture Diff in the UI.
    fp_parts = [
        f"{n['id']}:{n['stage']}:{n['route_count']}:{n['file_count']}:{n['automation_mode']}"
        for n in sorted(nodes, key=lambda x: x["id"])
    ] + [
        f"e:{e['source']}->{e['target']}:{e['kind']}:{e['ast_imports']}"
        for e in sorted(edges, key=lambda x: x["id"])
    ]
    topology_hash = hashlib.sha256("\n".join(fp_parts).encode("utf-8")).hexdigest()[:16]

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 1)
    log.debug(
        "architecture_topology_built",
        nodes=len(nodes),
        edges=len(edges),
        routes=total_routes,
        elapsed_ms=elapsed_ms,
    )

    # Merge live HTTP bus pulses ahead of store-derived recent events.
    bus_events = get_flow_event_bus(app).recent(limit=12)
    merged_events = bus_events + live_info["recent_events"]
    merged_events.sort(key=lambda item: str(item.get("at") or ""), reverse=True)

    git_head = _read_git_head()
    summary_payload = {
        "total_nodes": len(nodes),
        "discovered_nodes": sum(1 for n in nodes if n["discovered"]),
        "total_routes": total_routes,
        "total_py_files": static_info["total_py_files"],
        "total_py_lines": static_info["total_py_lines"],
        "total_edges": len(edges),
        "ast_verified_edges": sum(1 for e in edges if e["verified_by_ast"]),
        "rsi_feedback_edges": sum(1 for e in edges if e["kind"] == "rsi_feedback"),
        "automation_readiness_pct": auto_ratio,
        "automation_breakdown": {
            "auto": auto_count,
            "hybrid": hybrid_count,
            "manual_gate": manual_count,
        },
        "runtime": live_info["summary_counters"],
        "active_witness_flags": live_info["witness_flags"],
    }
    live_brief = _build_live_brief(
        app=app,
        live_info=live_info,
        bus_events=bus_events,
        nodes=nodes,
        summary=summary_payload,
        git_head=git_head,
    )

    return {
        "schema": "rwb-architecture-topology-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "git_head": git_head,
        "topology_hash": topology_hash,
        "build_ms": elapsed_ms,
        "summary": summary_payload,
        "stages": [
            {
                "id": s.id,
                "code": s.code,
                "title": s.title,
                "subtitle": s.subtitle,
                "order": s.order,
            }
            for s in STAGES
        ],
        "nodes": nodes,
        "edges": edges,
        "recent_events": merged_events[:20],
        "live_brief": live_brief,
    }


def _build_live_brief(
    *,
    app: Any,
    live_info: dict[str, Any],
    bus_events: list[dict[str, Any]],
    nodes: list[dict[str, Any]],
    summary: dict[str, Any],
    git_head: str | None,
) -> dict[str, Any]:
    """Assemble the 8-dimension RWB live mission brief with zero cold I/O."""
    now_dt = datetime.now(UTC)
    now_iso = now_dt.isoformat()
    brief_data: dict[str, Any] = live_info.get("brief_data") or {}
    counters: dict[str, Any] = live_info.get("summary_counters") or {}

    doing: list[dict[str, Any]] = list(brief_data.get("doing") or [])
    tasks: list[dict[str, Any]] = list(brief_data.get("tasks") or [])
    issues: list[dict[str, Any]] = list(brief_data.get("issues") or [])
    blockers: list[dict[str, Any]] = list(brief_data.get("blockers") or [])
    outputs: list[dict[str, Any]] = list(brief_data.get("outputs") or [])
    freshness: list[dict[str, Any]] = []
    evolution: list[dict[str, Any]] = []
    guardrails: list[dict[str, Any]] = []

    node_href_map = {n["id"]: str(n.get("href") or "#/overview") for n in nodes}
    node_short_map = {
        n["id"]: str(n.get("short_title") or n.get("title") or n["id"]) for n in nodes
    }

    # Supplement `doing` with fresh (<12s) real business HTTP operations from LiveFlowEventBus
    fresh_bus_added = 0
    for ev in bus_events[:5]:
        if fresh_bus_added >= 3:
            break
        at_raw = ev.get("at")
        if not isinstance(at_raw, str):
            continue
        try:
            ev_dt = datetime.fromisoformat(at_raw)
            if ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=UTC)
            age_sec = (now_dt - ev_dt).total_seconds()
        except ValueError:
            continue
        if age_sec > 12.0:
            continue
        ev_method = str(ev.get("method") or "GET")
        ev_raw_path = str(ev.get("path") or "")
        ev_full_path = (
            ev_raw_path
            if ev_raw_path.startswith(("/api/", "/mcp"))
            else f"/api/research{ev_raw_path}"
        )
        status_code = int(ev.get("status_code") or 200)
        if not should_publish_flow_event(
            method=ev_method, path=ev_full_path, status_code=status_code
        ):
            continue
        ev_node = str(ev.get("node_id") or "operations")
        ev_href = node_href_map.get(ev_node, "#/overview")
        cn_title, cn_detail = _translate_http_bus_event(ev, node_short_map)
        if status_code >= 400:
            issues.insert(
                0,
                _make_brief_item(
                    item_id=f"issue-bus-{ev.get('id', fresh_bus_added)}",
                    title=f"{cn_title}失败",
                    detail=cn_detail,
                    node_id=ev_node,
                    href=ev_href,
                    severity="danger",
                    status="http_error",
                    at=at_raw,
                    quick_action={"kind": "ask_fingpt", "label": "让 FinGPT 诊断"},
                ),
            )
        else:
            doing.insert(
                0,
                _make_brief_item(
                    item_id=f"doing-bus-{ev.get('id', fresh_bus_added)}",
                    title=cn_title,
                    detail=cn_detail,
                    node_id=ev_node,
                    href=ev_href,
                    severity="warning" if ev.get("tone") == "warning" else "success",
                    status="live_http",
                    at=at_raw,
                ),
            )
        fresh_bus_added += 1

    # Dimension 6: freshness (commercial core sources, public/MCP coverage, local PIT warehouse)
    try:
        comm_sources: list[dict[str, Any]] = list(brief_data.get("commercial_sources") or [])
        if comm_sources:
            comm_call = sum(1 for s in comm_sources if s.get("callable"))
            comm_cfg = sum(1 for s in comm_sources if s.get("configured"))
            comm_fail = sum(1 for s in comm_sources if s.get("failing"))
            sample_names = "、".join(
                f"{s['name']}({'可用' if s['callable'] else ('异常' if s['failing'] else '未配置')})"
                for s in comm_sources[:5]
            )
            freshness.append(
                _make_brief_item(
                    item_id="freshness-commercial-sources",
                    title=f"商业与机构核心源 ({comm_call}/{len(comm_sources)} 可用)",
                    detail=f"已配置 {comm_cfg} 个，异常 {comm_fail} 个 · {sample_names}",
                    node_id="datahub",
                    href="#/settings/data",
                    severity=(
                        "danger" if comm_fail > 0 else ("success" if comm_call > 0 else "warning")
                    ),
                    status=(
                        "degraded"
                        if comm_fail > 0
                        else ("healthy" if comm_call > 0 else "unconfigured")
                    ),
                    at=now_iso,
                )
            )
        pub_total = int(brief_data.get("public_sources_total") or 0)
        pub_call = int(brief_data.get("public_sources_callable") or 0)
        pub_fail = int(brief_data.get("public_sources_failing") or 0)
        if pub_total > 0:
            freshness.append(
                _make_brief_item(
                    item_id="freshness-public-mcp-sources",
                    title=f"公开行情与 MCP/宏观源 ({pub_call}/{pub_total} 可用)",
                    detail=(
                        f"其中 {pub_fail} 个已配置源存在探测异常，其余链路正常可调"
                        if pub_fail > 0
                        else "所有已配置公开与宏观资讯源探测健康"
                    ),
                    node_id="datahub",
                    href="#/settings/data",
                    severity="warning" if pub_fail > 0 else "success",
                    status="degraded" if pub_fail > 0 else "healthy",
                    at=now_iso,
                )
            )
        elif int(counters.get("data_sources_total") or 0) > 0:
            ds_call = int(counters.get("data_sources_callable") or 0)
            ds_tot = int(counters.get("data_sources_total") or 0)
            ds_fail = int(counters.get("data_sources_failing") or 0)
            freshness.append(
                _make_brief_item(
                    item_id="freshness-datahub-total",
                    title=f"DataHub 数据源覆盖 ({ds_call}/{ds_tot} 可用)",
                    detail=f"异常源 {ds_fail} 个",
                    node_id="datahub",
                    href="#/settings/data",
                    severity="warning" if ds_fail > 0 else "success",
                    status="degraded" if ds_fail > 0 else "healthy",
                    at=now_iso,
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_freshness_sources_skipped", error_type=type(exc).__name__)

    try:
        workdisk_root = Path("/Volumes/WorkDisk")
        workdisk_mounted = workdisk_root.exists()
        pit_hint_path = workdisk_root / "Data" / "RWB"
        pit_ready = pit_hint_path.exists() if workdisk_mounted else False
        research_obj = getattr(getattr(app, "state", None), "research", None)
        has_local_sync = getattr(research_obj, "local_sync", None) is not None
        if workdisk_mounted:
            freshness.append(
                _make_brief_item(
                    item_id="freshness-local-pit",
                    title=f"本地 PIT 研究湖 · {'已挂载可读' if pit_ready else '卷已挂载'}",
                    detail=(
                        f"WorkDisk 卷在线（{'Data/RWB 目录就绪' if pit_ready else '待初始化研究仓目录'}）"
                        + (" · 增量同步器已加载" if has_local_sync else "")
                    ),
                    node_id="local_store",
                    href="#/settings/knowledge",
                    severity="success" if pit_ready else "info",
                    status="mounted" if pit_ready else "partial",
                    at=now_iso,
                )
            )
        else:
            freshness.append(
                _make_brief_item(
                    item_id="freshness-local-pit",
                    title="本地 PIT 研究湖 · 标准本地路径",
                    detail="未检测到外置 /Volumes/WorkDisk，当前使用默认本地研究仓路径",
                    node_id="local_store",
                    href="#/settings/knowledge",
                    severity="info",
                    status="local_fallback",
                    at=now_iso,
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_freshness_pit_skipped", error_type=type(exc).__name__)

    # Dimension 7: evolution (DataHub RSI + automation readiness + top manual_gate bottlenecks)
    try:
        auto_pct = int(summary.get("automation_readiness_pct") or 0)
        ab = summary.get("automation_breakdown") or {}
        evolution.append(
            _make_brief_item(
                item_id="evolution-automation-readiness",
                title=f"全局自动化就绪度 {auto_pct}%",
                detail=(
                    f"全自动 {ab.get('auto', 0)} 个 · 人机协同 {ab.get('hybrid', 0)} 个 · "
                    f"人工门控 {ab.get('manual_gate', 0)} 个"
                ),
                node_id="rsi_research",
                href="#/fingpt?view=projects",
                severity="success" if auto_pct >= 70 else "info",
                status="measured",
                at=now_iso,
            )
        )
        if (
            brief_data.get("rsi_probed")
            or int(counters.get("rsi_active_rules") or 0) > 0
            or int(counters.get("rsi_pending_proposals") or 0) > 0
        ):
            active_r = int(counters.get("rsi_active_rules") or 0)
            pending_p = int(counters.get("rsi_pending_proposals") or 0)
            fr = float(brief_data.get("rsi_friction_rate") or 0.0)
            evolution.append(
                _make_brief_item(
                    item_id="evolution-datahub-rsi",
                    title=f"工具级 RSI：{active_r} 条生效规则 / {pending_p} 条待审",
                    detail=f"当前工具摩擦率 {fr * 100:.1f}% · 自动聚合报错并重放验证参数/路由补丁",
                    node_id="rsi_datahub",
                    href="#/settings/data",
                    severity="warning" if (pending_p > 0 or fr >= 0.1) else "success",
                    status="pending_approval" if pending_p > 0 else "active",
                    at=now_iso,
                )
            )

        gate_guidance = {
            "dq_governance": "为已验证低风险源开放自动晋升白名单，可减少数据接入人工等待",
            "reports": "对校验全绿且无缺数的周期研报启用条件自动定稿，可显著缩短交付周期",
            "automation_gate": "为低风险只读分析订阅配置免审白名单，可释放定时事件吞吐",
            "rsi_research": "为低回撤参数微调建立沙箱自动复核门，加速策略闭环迭代",
        }
        manual_nodes = [n for n in nodes if n.get("automation_mode") == "manual_gate"]
        priority_order = ("dq_governance", "reports", "automation_gate", "rsi_research")
        manual_nodes.sort(
            key=lambda n: (
                priority_order.index(n["id"]) if n["id"] in priority_order else 99,
                n["id"],
            )
        )
        for mn in manual_nodes[:3]:
            nid = str(mn["id"])
            evolution.append(
                _make_brief_item(
                    item_id=f"evolution-gate-{nid}",
                    title=f"去人工化瓶颈：{mn.get('short_title') or nid}",
                    detail=gate_guidance.get(
                        nid,
                        "当前为人工门控节点，建议为低风险确定性路径补充自动化校验白名单",
                    ),
                    node_id=nid,
                    href=str(mn.get("href") or "#/settings/operations"),
                    severity="warning",
                    status="manual_gate",
                    at=now_iso,
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_evolution_skipped", error_type=type(exc).__name__)

    # Dimension 8: guardrails (disk usage, external harness/runtime status, git head & mounted surface)
    try:
        disk_targets: list[tuple[str, Path]] = [("系统盘", _REPO_ROOT)]
        workdisk_path = Path("/Volumes/WorkDisk")
        if workdisk_path.exists():
            disk_targets.append(("WorkDisk", workdisk_path))
        for label, dpath in disk_targets:
            usage = shutil.disk_usage(dpath)
            free_gib = usage.free / (1024.0**3)
            total_gib = usage.total / (1024.0**3)
            sev = "danger" if free_gib < 5.0 else ("warning" if free_gib < 15.0 else "info")
            guardrails.append(
                _make_brief_item(
                    item_id=f"guardrail-disk-{hashlib.sha1(label.encode('utf-8')).hexdigest()[:6]}",
                    title=f"{label}可用空间 {free_gib:.1f} GiB",
                    detail=f"总容量 {total_gib:.1f} GiB · 剩余 {free_gib:.1f} GiB（<15 GiB 告警 / <5 GiB 高危）",
                    node_id="operations",
                    href="#/settings/operations",
                    severity=sev,
                    status="low_disk" if sev != "info" else "healthy",
                    at=now_iso,
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_guardrail_disk_skipped", error_type=type(exc).__name__)

    try:
        hs = brief_data.get("harness_summary")
        if isinstance(hs, dict):
            connected_list = hs.get("connected") or []
            def_model = hs.get("default_model")
            model_desc = (
                f"{def_model.get('provider')}/{def_model.get('model')}"
                if isinstance(def_model, dict) and def_model.get("model")
                else "未指定默认模型"
            )
            reg_ok = hs.get("registry_initialized")
            reg_allowed = hs.get("registry_allowed")
            harness_state = (
                "已连接"
                if connected_list
                else ("外置注册表就绪" if (reg_ok and reg_allowed is not False) else "按需懒加载")
            )
            guardrails.append(
                _make_brief_item(
                    item_id="guardrail-harness-runtime",
                    title=f"AI 底座与运行时：{harness_state}",
                    detail=f"默认模型 {model_desc}"
                    + (f" · 已连通道 {', '.join(connected_list)}" if connected_list else ""),
                    node_id="fingpt",
                    href="#/settings/operations",
                    severity="success" if (connected_list or reg_ok) else "info",
                    status="connected" if connected_list else "standby",
                    at=now_iso,
                )
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("architecture_topology_guardrail_harness_skipped", error_type=type(exc).__name__)

    guardrails.append(
        _make_brief_item(
            item_id="guardrail-code-baseline",
            title=f"代码基线 {git_head or 'local'}",
            detail=(
                f"挂载 {summary.get('total_routes', 0)} 条路由 · "
                f"{summary.get('total_py_files', 0)} 个后端文件 · "
                f"{summary.get('ast_verified_edges', 0)} 条 AST 实证依赖"
            ),
            node_id="operations",
            href="#/overview",
            severity="info",
            status="verified",
            at=now_iso,
        )
    )

    # Build real-only chronological activity timeline (`activity_ticks`, oldest -> newest, max 24)
    # and slow-edge aggregation (`slow_edges`, duration_ms >= 2000ms)
    raw_ticks: list[dict[str, Any]] = list(brief_data.get("activity_ticks") or [])
    slow_buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    for ev in get_flow_event_bus(app).recent(limit=64):
        ev_method = str(ev.get("method") or "GET")
        ev_raw_path = str(ev.get("path") or "")
        ev_full_path = (
            ev_raw_path
            if ev_raw_path.startswith(("/api/", "/mcp"))
            else f"/api/research{ev_raw_path}"
        )
        status_code = int(ev.get("status_code") or 200)
        if not should_publish_flow_event(
            method=ev_method, path=ev_full_path, status_code=status_code
        ):
            continue
        ev_node = str(ev.get("node_id") or "operations")
        ev_target = str(ev.get("target_node_id") or _LIVE_EDGE_PARTNER.get(ev_node) or ev_node)
        dur_val = ev.get("duration_ms")
        if isinstance(dur_val, (int, float)) and float(dur_val) >= 2000.0:
            slow_buckets[(ev_node, ev_target)].append(float(dur_val))
        if len(raw_ticks) < 48:
            cn_label, _cn_detail = _translate_http_bus_event(ev, node_short_map)
            raw_tone = str(ev.get("tone") or "info")
            tick_tone = raw_tone if raw_tone in {"success", "warning", "danger", "info"} else "info"
            raw_ticks.append(
                {
                    "id": f"tick-bus-{ev.get('id', '')}",
                    "at": str(ev.get("at") or now_iso),
                    "node_id": ev_node,
                    "label": cn_label,
                    "tone": tick_tone,
                    "duration_ms": (
                        round(float(dur_val), 1) if isinstance(dur_val, (int, float)) else None
                    ),
                    "hops": _resolve_event_hops(ev_full_path, ev_node, ev.get("target_node_id")),
                }
            )
    dedup_ticks: dict[str, dict[str, Any]] = {}
    for tk in raw_ticks:
        tid = str(tk.get("id") or "")
        if tid and tid not in dedup_ticks:
            dedup_ticks[tid] = tk
    sorted_ticks = sorted(dedup_ticks.values(), key=lambda item: str(item.get("at") or ""))[-24:]

    slow_edges: list[dict[str, Any]] = []
    for (src_id, dst_id), durations in slow_buckets.items():
        slow_edges.append(
            {
                "source": src_id,
                "target": dst_id,
                "max_ms": round(max(durations), 1),
                "avg_ms": round(sum(durations) / len(durations), 1),
                "count": len(durations),
            }
        )
    slow_edges.sort(key=lambda item: (-float(item["max_ms"]), -int(item["count"])))
    slow_edges = slow_edges[:5]

    doing_clean = _dedupe_live_brief_items(doing, mode="simple")[:12]
    tasks_clean = _dedupe_live_brief_items(tasks, mode="simple")[:14]
    issues_clean = _dedupe_live_brief_items(issues, mode="simple")[:12]
    blockers_clean = _dedupe_live_brief_items(blockers, mode="blockers")[:12]
    outputs_clean = [{k: v for k, v in it.items() if not k.startswith("_")} for it in outputs[:10]]
    freshness_clean = freshness[:8]
    evolution_clean = evolution[:8]
    guardrails_clean = guardrails[:8]

    # Direction 7 + v27 Item 4B — RSI Autonomy Summary enriched with real live counts
    ab = summary.get("automation_breakdown") or {}
    manual_priority = ("dq_governance", "reports", "automation_gate", "rsi_research")
    gate_nodes = [n for n in nodes if n.get("automation_mode") == "manual_gate"]
    gate_nodes.sort(
        key=lambda n: (
            manual_priority.index(n["id"]) if n["id"] in manual_priority else 99,
            n["id"],
        )
    )
    blocker_counts_by_node: Counter[str] = Counter(
        str(b.get("node_id") or "") for b in blockers_clean
    )
    remaining_gates: list[dict[str, Any]] = []
    for gn in gate_nodes:
        gid = str(gn["id"])
        g_blockers = int(blocker_counts_by_node.get(gid, 0))
        g_proposals = (
            int(counters.get("rsi_pending_proposals") or 0)
            if gid in {"rsi_research", "rsi_datahub"}
            else 0
        )
        if gid == "reports":
            aw = int(counters.get("workflows_awaiting_review") or 0)
            blk = int(counters.get("workflows_blocked") or 0)
            parts: list[str] = []
            if aw > 0:
                parts.append(f"待审 {aw}")
            if blk > 0:
                parts.append(f"缺数 {blk}")
            live_summary = " · ".join(parts) if parts else "运行平稳"
        elif gid == "dq_governance":
            core_f = int(counters.get("data_sources_core_failing") or 0)
            ds_call = int(counters.get("data_sources_callable") or 0)
            ds_tot = int(counters.get("data_sources_total") or 0)
            if core_f > 0:
                live_summary = f"核心异常 {core_f} · 在线 {ds_call}/{ds_tot}"
            elif g_blockers > 0:
                live_summary = f"待审批源 {g_blockers}"
            elif ds_tot > 0:
                live_summary = f"在线 {ds_call}/{ds_tot}"
            else:
                live_summary = "运行平稳"
        elif gid == "automation_gate":
            auto_fail = int(counters.get("automation_events_failed") or 0)
            auto_tot = int(counters.get("automation_events_total") or 0)
            if auto_fail > 0:
                live_summary = f"异常/拦截 {auto_fail} · 队列 {auto_tot}"
            elif g_blockers > 0:
                live_summary = f"待审批 {g_blockers}"
            elif auto_tot > 0:
                live_summary = f"队列 {auto_tot}"
            else:
                live_summary = "运行平稳"
        elif gid in {"rsi_research", "rsi_datahub"}:
            rsi_r = int(counters.get("rsi_active_rules") or 0)
            if g_proposals > 0 or rsi_r > 0:
                live_summary = f"待审提案 {g_proposals} · 生效规则 {rsi_r}"
            else:
                live_summary = "闭环待命"
        else:
            live_summary = f"待处理 {g_blockers} 项" if g_blockers > 0 else "运行平稳"
        remaining_gates.append(
            {
                "node_id": gid,
                "title": str(gn.get("short_title") or gn.get("title") or gid),
                "reason": _GATE_AUTONOMY_REASONS.get(
                    gid,
                    "人工门控节点，可为确定性低风险路径配置自动放行白名单",
                ),
                "blocker_count": g_blockers,
                "proposal_count": g_proposals,
                "live_summary": live_summary,
            }
        )
    autonomy_summary = {
        "pct": int(summary.get("automation_readiness_pct") or 0),
        "auto": int(ab.get("auto", 0)),
        "hybrid": int(ab.get("hybrid", 0)),
        "manual_gate": int(ab.get("manual_gate", 0)),
        "remaining_gates": remaining_gates,
    }

    return {
        "doing": doing_clean,
        "tasks": tasks_clean,
        "issues": issues_clean,
        "blockers": blockers_clean,
        "outputs": outputs_clean,
        "freshness": freshness_clean,
        "evolution": evolution_clean,
        "guardrails": guardrails_clean,
        "activity_ticks": sorted_ticks,
        "slow_edges": slow_edges,
        "autonomy": autonomy_summary,
        "counts": {
            "doing": len(doing_clean),
            "tasks": len(tasks_clean),
            "issues": len(issues_clean),
            "blockers": len(blockers_clean),
            "outputs": len(outputs_clean),
            "freshness": len(freshness_clean),
            "evolution": len(evolution_clean),
            "guardrails": len(guardrails_clean),
        },
    }


_DATAHUB_INTERNAL_STAGES: tuple[_StageSpec, ...] = (
    _StageSpec(
        "dh_ingress", "D4", "入口与四通道契约层", "HTTP 路由 · 治理/RSI 路由 · 统一任务契约", 1
    ),
    _StageSpec(
        "dh_broker",
        "D3",
        "核心调度、目录与容错层",
        "DataHub 总控 · Broker 选路 · 凭据与健康探针",
        2,
    ),
    _StageSpec(
        "dh_storage", "D2", "快照、研究仓与桥接层", "不可变冻结快照 · 本地 PIT 读穿 · 本机数据桥", 3
    ),
    _StageSpec(
        "dh_providers",
        "D1",
        "上游数据源 Provider 矩阵",
        "商业终端 · 国金/MySQL · 公开行情源 · 金融 MCP/资讯",
        4,
    ),
)

_DATAHUB_SUB_SPECS: tuple[tuple[str, str, str, str, str, str, str, tuple[str, ...]], ...] = (
    # (id, stage, title, short_title, icon, auto_mode, summary, file_match_tokens)
    (
        "dh_http_routes",
        "dh_ingress",
        "HTTP & 执行路由入口",
        "HTTP 路由",
        "send",
        "auto",
        "暴露 /api/research/data/* 与工具执行端点，校验请求参数并调用 DataHub 总控。",
        ("routes.py", "execution_routes.py", "execution/"),
    ),
    (
        "dh_gov_rsi_routes",
        "dh_ingress",
        "治理 / 接入 / RSI 路由",
        "治理与 RSI",
        "shield",
        "hybrid",
        "承载数据源准入治理、新源 Onboarding 审核与工具级 RSI 提案闭环。",
        ("governance", "onboarding", "rsi"),
    ),
    (
        "dh_contracts",
        "dh_ingress",
        "四通道统一契约与口径",
        "任务契约",
        "code",
        "auto",
        "定义 7 域 52 工具统一 Schema、复权/分时/校验规则，供 HTTP/MCP/DSH/CLI 共用。",
        ("contract", "domains.py", "task_contracts.py"),
    ),
    (
        "dh_core",
        "dh_broker",
        "DataHub 总控与目录编排",
        "总控与目录",
        "cpu",
        "auto",
        "聚合数据源就绪度目录、查询规划、PIT 门面与只读 Harness/市场读取器。",
        (
            "__init__.py",
            "catalog.py",
            "planning.py",
            "pit_facade.py",
            "harness_reader.py",
            "market_reader.py",
            "desk_",
        ),
    ),
    (
        "dh_broker_engine",
        "dh_broker",
        "Broker 选路、互证与容错",
        "Broker 调度",
        "network",
        "auto",
        "按优先级与可用性路由上游 Provider，执行多源互证、降级回退与并发执行统计。",
        (
            "broker.py",
            "reliability.py",
            "corroboration.py",
            "fallback",
            "worker_activity.py",
            "market_session",
            "daily_host.py",
            "monthly_facts.py",
        ),
    ),
    (
        "dh_connections",
        "dh_broker",
        "凭据连接与健康探针",
        "连接与探针",
        "key",
        "manual_gate",
        "管理外部源配置清单、OS Keychain 连接状态与定时/按需可用性探测。",
        ("connection", "probe", "external_sources"),
    ),
    (
        "dh_snapshots",
        "dh_storage",
        "冻结快照与证据归档",
        "冻结快照",
        "archive",
        "auto",
        "将每次查询结果冻结为不可变快照，记录原件哈希、更正登记与证据访问审计。",
        ("snapshot", "frozen_archive.py", "evidence_access.py", "correction"),
    ),
    (
        "dh_warehouse",
        "dh_storage",
        "研究仓与本地 PIT 读穿",
        "研究仓读穿",
        "layers",
        "auto",
        "历史窗口毫秒直读 WorkDisk PIT 研究湖，缺失交易日自动向上游补拉拼接。",
        ("warehouse", "local_readthrough", "local_finance.py", "bea_archive"),
    ),
    (
        "dh_bridge",
        "dh_storage",
        "本机数据桥协议层",
        "本机数据桥",
        "plug",
        "hybrid",
        "非主租户隔离转发通道，经长轮询中枢将查询安全委托至用户本人电脑执行。",
        ("bridge_", "host_protocol.py"),
    ),
    (
        "dh_prov_commercial",
        "dh_providers",
        "商业终端 Provider",
        "Wind/天软/iFinD",
        "database",
        "hybrid",
        "接入 Wind、天软 CJPY、iFinD、岗底斯与 AlphaDesk 等机构商业数据源。",
        (
            "providers_wind",
            "providers_cjpy",
            "ifind_client",
            "providers_gsdatabase",
            "providers_alphadesk",
        ),
    ),
    (
        "dh_prov_gj_mysql",
        "dh_providers",
        "国金证券 & 量化 MySQL",
        "国金 / MySQL",
        "table",
        "auto",
        "国金权益/衍生品/指数查询协议与外部量化 MySQL 只读索引链路。",
        ("gjresearch", "providers_quant_mysql", "providers_mysql"),
    ),
    (
        "dh_prov_public",
        "dh_providers",
        "公开行情与开源 Provider",
        "公开行情源",
        "globe",
        "auto",
        "AkShare、BaoStock、Tushare、OpenBB、腾讯日线、全球指数与大宗现货免费链路。",
        (
            "providers_akshare",
            "providers_baostock",
            "providers_tushare",
            "providers_openbb",
            "providers_tencent",
            "providers_global",
            "providers_public",
            "providers_market",
            "providers_bond",
            "providers_fund",
            "providers_analytics",
            "providers_phase6",
            "overseas_ind",
            "providers.py",
            "provider_http.py",
        ),
    ),
    (
        "dh_prov_mcp_intel",
        "dh_providers",
        "金融 MCP、资讯与宏观参考",
        "MCP / 宏观源",
        "radar",
        "auto",
        "金融 MCP 网关、快讯/公告/财联社源以及 Fed/BEA/WGC/KAPSARC 国际宏观参考。",
        (
            "providers_finance",
            "providers_intel",
            "providers_event",
            "providers_cnstock",
            "providers_web_search",
            "providers_nyfed",
            "providers_wgc",
            "providers_kapsarc",
            "providers_reference",
            "providers_bea",
            "providers_external",
        ),
    ),
)

_GENERIC_INTERNAL_STAGES: tuple[_StageSpec, ...] = (
    _StageSpec("mod_routes", "M4", "接口与路由入口层", "HTTP / FastAPI 路由与请求参数校验", 1),
    _StageSpec("mod_service", "M3", "核心编排与引擎层", "业务逻辑、工作流引擎、雷达与调度服务", 2),
    _StageSpec("mod_models", "M2", "模型、契约与规则层", "数据结构、Schema、策略规则与辅助算法", 3),
    _StageSpec("mod_storage", "M1", "存储、桥接与适配层", "SQLite 持久化、外部适配与跨模块桥接", 4),
)


@dataclass(frozen=True)
class _InternalSubnodeSpec:
    id: str
    stage: str
    title: str
    short_title: str
    icon: str
    automation_mode: str
    summary: str
    file_tokens: tuple[str, ...]
    route_tokens: tuple[str, ...] = ()


@dataclass(frozen=True)
class _ModuleInternalSpec:
    stages: tuple[_StageSpec, ...]
    subnodes: tuple[_InternalSubnodeSpec, ...]
    canonical_edges: tuple[tuple[str, str, str, str], ...]
    fallback_subnode_id: str
    extra_py_prefixes: tuple[str, ...] = ()


_MODULE_INTERNAL_SPECS: dict[str, _ModuleInternalSpec] = {
    # L1 · 本地 PIT 研究湖
    "local_store": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "ls_ingress", "M4", "查询与接口入口层", "HTTP 路由 · PIT 湖门面 · 状态预览", 1
            ),
            _StageSpec(
                "ls_reader",
                "M3",
                "统一读穿与加速引擎层",
                "Unified Reader · DuckDB 加速 · 非行情查询",
                2,
            ),
            _StageSpec(
                "ls_ingest", "M2", "多域同步与增量入库层", "同步调度 · 行情/财务/宏观与本地导入", 3
            ),
            _StageSpec(
                "ls_storage",
                "M1",
                "WorkDisk 存储与契约底座",
                "Parquet/SQLite 仓 · WorkDisk 卷管理",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "ls_routes",
                "ls_ingress",
                "研究湖 HTTP 路由与门面",
                "路由与门面",
                "send",
                "auto",
                "暴露 PIT 研究湖状态、查询与同步接口，并提供跨模块 pit_lake 门面入口。",
                ("local_store/routes.py", "pit_lake.py", "local_store/__init__.py"),
                ("/local-store", "/pit"),
            ),
            _InternalSubnodeSpec(
                "ls_preview",
                "ls_ingress",
                "库状态诊断与数据预览",
                "状态与预览",
                "gauge",
                "auto",
                "统计各数据集覆盖窗口、新鲜度与表级健康状态，输出前端预览投影。",
                ("status_and_preview.py",),
                ("/status", "/preview"),
            ),
            _InternalSubnodeSpec(
                "ls_duckdb_accel",
                "ls_reader",
                "DuckDB 向量加速与缓存",
                "DuckDB 加速",
                "cpu",
                "auto",
                "基于 DuckDB 对 Parquet 切片执行列式聚合加速，并维护查询热缓存。",
                ("duckdb_accel.py", "lake_reader/cache.py"),
            ),
            _InternalSubnodeSpec(
                "ls_non_bar",
                "ls_reader",
                "财务、宏观与非行情查询",
                "非行情查询",
                "table",
                "auto",
                "提供时点财报、估值因子、宏观指标与公告事件的只读截面查询。",
                ("non_bar_queries.py",),
            ),
            _InternalSubnodeSpec(
                "ls_unified_reader",
                "ls_reader",
                "统一湖读穿与日线查询",
                "统一读穿",
                "layers",
                "auto",
                "按不复权日线与独立复权因子动态拼装标准序列，支撑上层毫秒级读穿。",
                (
                    "unified_lake_reader.py",
                    "local_store/reader.py",
                    "lake_reader/helpers.py",
                    "lake_reader/__init__.py",
                ),
            ),
            _InternalSubnodeSpec(
                "ls_domain_ingestors",
                "ls_ingest",
                "多域入库与本地导入器",
                "多域入库",
                "plug",
                "auto",
                "分别处理行情日线、基本面/宏观/新闻以及本地历史文件导入落盘。",
                ("ingest_parts/market.py", "fundamentals_macro_news.py", "local_importers.py"),
            ),
            _InternalSubnodeSpec(
                "ls_sync_engine",
                "ls_ingest",
                "增量同步调度与注册表",
                "同步调度",
                "zap",
                "auto",
                "编排增量补数任务、注册多域导入器并管理断点续传与失败重试。",
                ("sync_engine.py", "ingestors.py", "ingest_parts/"),
            ),
            _InternalSubnodeSpec(
                "ls_workdisk",
                "ls_storage",
                "WorkDisk 挂载与卷管理",
                "WorkDisk 卷",
                "archive",
                "hybrid",
                "校验外置 WorkDisk 卷身份与目录布局，保障大数据仓安全读写。",
                ("workdisk.py",),
            ),
            _InternalSubnodeSpec(
                "ls_storage_core",
                "ls_storage",
                "PIT 仓存储引擎与模型",
                "存储与模型",
                "database",
                "auto",
                "管理 Option-A Parquet/SQLite 元数据、表契约与原子提交持久化。",
                ("local_store/storage.py", "local_store/models.py"),
            ),
        ),
        canonical_edges=(
            ("ls_workdisk", "ls_storage_core", "dataflow", "WorkDisk 分区卷承载 Parquet/SQLite 仓"),
            ("ls_storage_core", "ls_domain_ingestors", "dataflow", "统一表契约与原子写入接口"),
            (
                "ls_domain_ingestors",
                "ls_sync_engine",
                "dataflow",
                "行情/财务/本地导入器执行增量入库",
            ),
            ("ls_storage_core", "ls_duckdb_accel", "dataflow", "只读列式切片加载与查询缓存"),
            ("ls_storage_core", "ls_unified_reader", "dataflow", "不复权日线与独立复权因子读穿"),
            ("ls_duckdb_accel", "ls_unified_reader", "dataflow", "DuckDB 向量聚合加速结果"),
            ("ls_duckdb_accel", "ls_non_bar", "dataflow", "财报与宏观时点截面加速查询"),
            ("ls_sync_engine", "ls_preview", "dataflow", "同步进度与覆盖度体检汇总"),
            ("ls_unified_reader", "ls_routes", "dataflow", "响应 PIT 湖只读查询请求"),
            ("ls_non_bar", "ls_routes", "dataflow", "返回财务与宏观截面数据"),
            ("ls_preview", "ls_routes", "dataflow", "输出研究湖健康状态与预览快照"),
        ),
        fallback_subnode_id="ls_storage_core",
    ),
    # L1 · 知识库与研究 Wiki
    "knowledge": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "kb_ingress", "M4", "知识检索与接口入口层", "HTTP 路由 · 诊断配置 · 原文引用追踪", 1
            ),
            _StageSpec(
                "kb_service", "M3", "知识编排与入库流水线", "现行视图检索 · 研报入库与增量同步", 2
            ),
            _StageSpec(
                "kb_wiki", "M2", "Research Wiki 图谱索引层", "图谱金库 · Era 实体索引 · 图谱契约", 3
            ),
            _StageSpec(
                "kb_storage", "M1", "WeKnora 客户端与存储底座", "外部知识库适配 · 本地同步持久化", 4
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "kb_routes",
                "kb_ingress",
                "知识库路由与诊断入口",
                "知识路由",
                "send",
                "hybrid",
                "暴露 /api/research/knowledge 检索、同步配置与连接健康诊断端点。",
                (
                    "knowledge_backend/routes.py",
                    "diagnostics.py",
                    "configuration.py",
                    "knowledge_backend/__init__.py",
                ),
                ("/knowledge",),
            ),
            _InternalSubnodeSpec(
                "kb_citations",
                "kb_ingress",
                "原文片段冻结与引用追踪",
                "片段与引用",
                "document",
                "auto",
                "抽提命中的研报原文段落并绑定来源锚点，支撑可追溯报告引用。",
                ("passages.py", "report_citations.py"),
                ("/passages", "/citations"),
            ),
            _InternalSubnodeSpec(
                "kb_service_core",
                "kb_service",
                "知识检索与现行视图编排",
                "检索编排",
                "cpu",
                "hybrid",
                "编排单轮授权检索、聚合现行知识库视图与结构化响应模型。",
                ("knowledge_backend/service.py", "current.py", "knowledge_backend/models.py"),
            ),
            _InternalSubnodeSpec(
                "kb_sync_intake",
                "kb_service",
                "研报入库与增量同步引擎",
                "入库与同步",
                "zap",
                "auto",
                "将外部研报、会议纪要与本地文档解析切块并同步入知识库。",
                ("knowledge_backend/sync.py", "knowledge_backend/intake.py"),
            ),
            _InternalSubnodeSpec(
                "kb_wiki_index",
                "kb_wiki",
                "Wiki 语义索引与实体检索",
                "Wiki 索引",
                "book",
                "auto",
                "构建 research-wiki 倒排与主题实体索引，加速逻辑主线召回。",
                ("wiki_index.py",),
            ),
            _InternalSubnodeSpec(
                "kb_wiki_graph",
                "kb_wiki",
                "Wiki 图谱金库与结构契约",
                "图谱金库",
                "network",
                "auto",
                "维护 WorkDisk research-wiki 实体关系图谱金库与 Schema 规范。",
                ("llm_wiki/",),
            ),
            _InternalSubnodeSpec(
                "kb_client",
                "kb_storage",
                "WeKnora 外部知识库客户端",
                "WeKnora 适配",
                "plug",
                "hybrid",
                "封装 WeKnora 远端 API 协议、鉴权头与检索/文档上传调用。",
                ("knowledge_backend/client.py",),
            ),
            _InternalSubnodeSpec(
                "kb_store",
                "kb_storage",
                "本地知识库与同步持久化",
                "本地持久化",
                "database",
                "auto",
                "持久化本地知识条目元数据、同步游标与增量去重状态。",
                ("knowledge_backend/storage.py", "sync_storage.py"),
            ),
        ),
        canonical_edges=(
            ("kb_client", "kb_sync_intake", "dataflow", "WeKnora 远端文档拉取与检索回调"),
            ("kb_store", "kb_sync_intake", "dataflow", "同步游标与去重状态读写"),
            ("kb_store", "kb_wiki_graph", "dataflow", "结构化研报条目沉淀至图谱金库"),
            ("kb_wiki_graph", "kb_wiki_index", "dataflow", "图谱实体与 Era 关系构建倒排索引"),
            ("kb_sync_intake", "kb_service_core", "dataflow", "最新入库语料进入现行检索视图"),
            ("kb_wiki_index", "kb_service_core", "dataflow", "Wiki 知识图谱命中结果融合"),
            ("kb_service_core", "kb_citations", "dataflow", "命中段落提取与来源锚定"),
            ("kb_service_core", "kb_routes", "dataflow", "响应单轮授权检索与知识查询"),
            ("kb_citations", "kb_routes", "dataflow", "返回冻结原文与引用证据"),
        ),
        fallback_subnode_id="kb_service_core",
    ),
    # L1 · MCP 与本机集成桥
    "mcp_bridge": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "mb_ingress",
                "M4",
                "MCP 协议与 OAuth 入口层",
                "MCP Server · OAuth 认证 · HTTP 路由",
                1,
            ),
            _StageSpec(
                "mb_facade",
                "M3",
                "工具门面与 PIT 研究桥层",
                "Harness 桥 · 工具契约 · PIT 研究桥",
                2,
            ),
            _StageSpec(
                "mb_runtime",
                "M2",
                "受管运行时与包安装沙箱层",
                "运行时沙箱 · 包解析安装 · MCP 注册表",
                3,
            ),
            _StageSpec(
                "mb_local",
                "M1",
                "本机集成与权限凭据底座",
                "本机应用验证 · 集成协调 · 授权与安装库",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "mb_oauth_policy",
                "mb_ingress",
                "OAuth 认证与访问策略门",
                "OAuth 策略",
                "shield",
                "manual_gate",
                "执行 OAuth 授权流、HTTP 访问边界控制、只读策略与运行时开关。",
                ("oauth", "http_policy.py", "read_policy.py", "mcp_runtime/control.py"),
                ("/oauth",),
            ),
            _InternalSubnodeSpec(
                "mb_server_routes",
                "mb_ingress",
                "MCP 服务端与 API 路由",
                "MCP 路由",
                "send",
                "hybrid",
                "暴露 /mcp 协议端点及运行时、注册表、本机集成与 PIT 桥接路由。",
                (
                    "mcp_facade/server.py",
                    "mcp_facade/pit_routes.py",
                    "mcp_runtime/routes.py",
                    "mcp_registry/routes.py",
                    "integrations/routes.py",
                    "local_integrations/routes.py",
                ),
                ("/mcp", "/api/research/mcp", "/local-integrations", "/integrations"),
            ),
            _InternalSubnodeSpec(
                "mb_pit_bridge",
                "mb_facade",
                "PIT 研究仓 MCP 专用桥",
                "PIT 研究桥",
                "layers",
                "auto",
                "将 WorkDisk PIT 研究湖只读分析能力封装为受控 MCP 工具集。",
                ("pit_research_bridge.py",),
            ),
            _InternalSubnodeSpec(
                "mb_facade_tools",
                "mb_facade",
                "Harness 门面与工具目录",
                "工具门面",
                "plug",
                "auto",
                "聚合外置 Harness MCP 工具定义、任务契约、后端适配与领域路由。",
                (
                    "mcp_facade/harness.py",
                    "mcp_facade/tools.py",
                    "mcp_facade/backend.py",
                    "mcp_facade/task_contracts.py",
                    "mcp_facade/models.py",
                    "mcp_facade/domains.py",
                    "mcp_facade/config.py",
                    "mcp_facade/__init__.py",
                ),
            ),
            _InternalSubnodeSpec(
                "mb_auth_store",
                "mb_local",
                "授权账本、凭据与安装存储",
                "授权与凭据",
                "key",
                "manual_gate",
                "持久化个人 Bearer PAT、OAuth 授权记录、安装清单与安全凭据引用。",
                ("authorization", "installation_store.py", "credentials.py"),
            ),
            _InternalSubnodeSpec(
                "mb_pkg_registry",
                "mb_runtime",
                "MCP 包解析安装与注册表",
                "包管理与注册",
                "grid",
                "hybrid",
                "负责第三方 MCP 包依赖规划、安全安装、目录发布与版本同步。",
                (
                    "package_resolver.py",
                    "package_installer.py",
                    "package_planner.py",
                    "mcp_registry/",
                ),
            ),
            _InternalSubnodeSpec(
                "mb_runtime_host",
                "mb_runtime",
                "受管运行时与沙箱宿主",
                "运行时沙箱",
                "cpu",
                "hybrid",
                "托管受控 MCP 进程、沙箱隔离执行、传输协议与调用证据留痕。",
                ("mcp_runtime/",),
            ),
            _InternalSubnodeSpec(
                "mb_local_integ",
                "mb_local",
                "本机环境探测与集成协调",
                "本机集成协调",
                "radar",
                "hybrid",
                "探测并核验本机 Office/浏览器/商业终端集成状态，协调本地执行。",
                ("local_integrations/", "integrations/"),
            ),
        ),
        canonical_edges=(
            ("mb_auth_store", "mb_runtime_host", "dataflow", "个人 PAT 与安装清单注入运行时"),
            ("mb_auth_store", "mb_oauth_policy", "dataflow", "OAuth 令牌与只读权限校验"),
            ("mb_local_integ", "mb_runtime_host", "dataflow", "本机应用探针与集成状态汇总"),
            ("mb_pkg_registry", "mb_runtime_host", "dataflow", "解析并装载受管 MCP 工具包"),
            ("mb_runtime_host", "mb_facade_tools", "dataflow", "沙箱工具执行结果回传门面"),
            ("mb_pit_bridge", "mb_facade_tools", "dataflow", "PIT 研究仓专用工具桥接"),
            ("mb_facade_tools", "mb_server_routes", "dataflow", "统一暴露 /mcp 与集成业务路由"),
            ("mb_oauth_policy", "mb_server_routes", "dataflow", "鉴权放行与 HTTP 策略拦截"),
        ),
        fallback_subnode_id="mb_runtime_host",
    ),
    # L2 · 数据治理与接入审批门
    "dq_governance": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "dq_ingress",
                "M4",
                "治理与接入审批路由层",
                "DQ 治理路由 · 新源 Onboarding 审批入口",
                1,
            ),
            _StageSpec(
                "dq_engine",
                "M3",
                "质量防火墙与准入编排层",
                "质量校验引擎 · 发现分诊 · 接入工作区",
                2,
            ),
            _StageSpec(
                "dq_schema",
                "M2",
                "数据字典、映射与漂移监控层",
                "统一字段字典 · 文档映射 · 漂移告警",
                3,
            ),
            _StageSpec(
                "dq_master",
                "M1",
                "语义主数据与合规许可底座",
                "语义主数据注册 · 存储写回许可策略",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "dq_gov_routes",
                "dq_ingress",
                "数据治理与成熟度路由",
                "治理路由",
                "shield",
                "manual_gate",
                "暴露存储写回许可评估、字段字典查询与数据源成熟度晋级接口。",
                ("governance_routes.py",),
                ("/governance",),
            ),
            _InternalSubnodeSpec(
                "dq_onboard_routes",
                "dq_ingress",
                "新源接入与晋升审批路由",
                "接入审批路由",
                "send",
                "manual_gate",
                "承载新数据源发现任务、映射等价核验、L4 验真与默认晋升审批。",
                ("onboarding_routes.py",),
                ("/onboarding",),
            ),
            _InternalSubnodeSpec(
                "dq_quality_engine",
                "dq_engine",
                "DQ 质量检查与防火墙引擎",
                "质量防火墙",
                "lock",
                "auto",
                "对行情与财务样本执行完整性、时效性、口径一致性校验并阻断脏数。",
                ("governance/quality_engine.py", "governance/__init__.py"),
            ),
            _InternalSubnodeSpec(
                "dq_onboard_flow",
                "dq_engine",
                "新源发现分诊与准入工作区",
                "准入工作区",
                "cpu",
                "manual_gate",
                "编排新源候选分诊、能力映射、准入门控状态机与人工审批流转。",
                (
                    "onboarding/workspace.py",
                    "onboarding/admission.py",
                    "onboarding/discovery_triage.py",
                    "onboarding/__init__.py",
                ),
            ),
            _InternalSubnodeSpec(
                "dq_dictionary",
                "dq_schema",
                "统一字段字典与文档映射",
                "字典与映射",
                "book",
                "auto",
                "维护全站标准金融字段字典，并将上游源文档字段自动映射对齐。",
                ("governance/data_dictionary.py", "onboarding/doc_mapping.py"),
            ),
            _InternalSubnodeSpec(
                "dq_drift_monitor",
                "dq_schema",
                "字段漂移与契约偏离监控",
                "漂移监控",
                "radar",
                "auto",
                "持续监测上游响应结构漂移与口径偏移，触发准入复核告警。",
                ("onboarding/drift_monitor.py",),
            ),
            _InternalSubnodeSpec(
                "dq_semantic_master",
                "dq_master",
                "语义主数据与实体规范库",
                "语义主数据",
                "database",
                "auto",
                "沉淀标的/指标/域语义主数据契约，统一多源跨市场标识映射。",
                ("governance/semantic_master.py",),
            ),
            _InternalSubnodeSpec(
                "dq_storage_license",
                "dq_master",
                "存储许可与写回合规策略",
                "合规许可",
                "key",
                "manual_gate",
                "管控商业数据源落盘、缓存时长与研究仓写回合规红线策略。",
                ("governance/storage_license.py",),
            ),
        ),
        canonical_edges=(
            ("dq_semantic_master", "dq_dictionary", "dataflow", "主数据实体与统一口径定义"),
            ("dq_storage_license", "dq_quality_engine", "dataflow", "商业源落盘写回许可红线校验"),
            ("dq_dictionary", "dq_quality_engine", "dataflow", "标准字段字典与类型规范输入"),
            ("dq_dictionary", "dq_onboard_flow", "dataflow", "新源能力映射与等价核验基准"),
            ("dq_drift_monitor", "dq_onboard_flow", "dataflow", "线上字段漂移预警触发准入复审"),
            ("dq_quality_engine", "dq_gov_routes", "dataflow", "质量评估与成熟度晋级回执"),
            ("dq_onboard_flow", "dq_onboard_routes", "dataflow", "L4 验证与默认晋升审批结论"),
            ("dq_drift_monitor", "dq_gov_routes", "rsi_feedback", "异常漂移回流治理规则降级复核"),
        ),
        fallback_subnode_id="dq_quality_engine",
        extra_py_prefixes=("datahub/governance/", "datahub/onboarding/"),
    ),
    # L2 · 排雷与策略验证引擎
    "veto_validation": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "vv_ingress", "M4", "验证任务与门禁入口层", "策略验证路由 · 数据集导入与事件查询", 1
            ),
            _StageSpec(
                "vv_gate", "M3", "硬红线 Veto 与 OOS 门禁层", "量化审计门 · 严格 OOS 防泄露锁", 2
            ),
            _StageSpec(
                "vv_engine",
                "M2",
                "统计检验与规则分析引擎层",
                "验证执行引擎 · 交易日自助法 · 排雷规则",
                3,
            ),
            _StageSpec(
                "vv_storage", "M1", "面板行情加载与回执存储层", "行情特征面板 · 验证回执持久化", 4
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "vv_routes",
                "vv_ingress",
                "策略验证 HTTP 路由入口",
                "验证路由",
                "send",
                "hybrid",
                "暴露验证数据集导入、检验运行创建、状态查询与命中事件明细端点。",
                ("strategy_validation/routes.py", "strategy_validation/__init__.py"),
                ("/strategy-validation", "/veto"),
            ),
            _InternalSubnodeSpec(
                "vv_quant_gate",
                "vv_gate",
                "Veto 硬红线与 OOS 审计门",
                "Veto / OOS 门",
                "lock",
                "manual_gate",
                "执行五大硬红线一票否决、严格 OOS 防重复释放锁与统一湖 PIT 核验。",
                ("quant_audit/",),
            ),
            _InternalSubnodeSpec(
                "vv_engine_core",
                "vv_engine",
                "定量验证执行与模型契约",
                "验证引擎",
                "cpu",
                "auto",
                "编排策略验证流水线、参数配置契约与批量规则评测执行。",
                ("strategy_validation/engine.py", "strategy_validation/models.py"),
            ),
            _InternalSubnodeSpec(
                "vv_rules_analysis",
                "vv_engine",
                "排雷规则与统计检验分析",
                "规则与统计",
                "flask",
                "auto",
                "实现量价滞涨、均线破位等排雷规则与交易日 Bootstrap 统计显著性检验。",
                ("strategy_validation/analysis.py", "strategy_validation/rules.py"),
            ),
            _InternalSubnodeSpec(
                "vv_market_panel",
                "vv_storage",
                "PIT 行情特征与涨跌停面板",
                "行情面板",
                "table",
                "auto",
                "构造复权均线特征、A 股涨跌停边界与未来窗口对照样本面板。",
                ("strategy_validation/market.py",),
            ),
            _InternalSubnodeSpec(
                "vv_store",
                "vv_storage",
                "验证任务与审计回执存储",
                "回执存储",
                "database",
                "auto",
                "持久化验证记录、运行摘要、命中事件与防篡改哈希回执。",
                ("strategy_validation/storage.py",),
            ),
        ),
        canonical_edges=(
            ("vv_market_panel", "vv_rules_analysis", "dataflow", "补齐复权特征与涨跌停边界样本"),
            ("vv_store", "vv_engine_core", "dataflow", "读写验证任务配置与历史回执"),
            (
                "vv_rules_analysis",
                "vv_engine_core",
                "dataflow",
                "规则命中率与 Bootstrap 显著性结论",
            ),
            ("vv_engine_core", "vv_quant_gate", "dataflow", "策略规格与样本外指标送交硬门禁"),
            ("vv_quant_gate", "vv_routes", "dataflow", "输出一票否决或放行审计报告"),
            ("vv_engine_core", "vv_routes", "dataflow", "响应验证运行与事件明细查询"),
        ),
        fallback_subnode_id="vv_engine_core",
    ),
    # L2 · 自动化调度与事件总线
    "automation_gate": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "ag_ingress",
                "M4",
                "调度、Bot 与任务路由层",
                "自动化路由 · Research Bots · 项目任务入口",
                1,
            ),
            _StageSpec(
                "ag_orchestrator",
                "M3",
                "调度执行与门控审批核心层",
                "总控调度 · 执行分发 · 条件门控与熔断",
                2,
            ),
            _StageSpec(
                "ag_event_window",
                "M2",
                "事件总线、草稿与更正窗口层",
                "订阅事件总线 · 更正时间窗 · 交接草稿",
                3,
            ),
            _StageSpec(
                "ag_channels",
                "M1",
                "通知传输与持久化适配层",
                "多通道外发 · 传输协议 · 模型与迁移",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "ag_routes",
                "ag_ingress",
                "自动化与项目任务路由",
                "调度路由",
                "send",
                "manual_gate",
                "暴露自动化任务管理、运行记录查询与项目级调度控制接口。",
                ("automation/routes.py", "project_task_routes.py", "automation/__init__.py"),
                ("/automations", "/automation-runs", "/project-tasks"),
            ),
            _InternalSubnodeSpec(
                "ag_bots",
                "ag_ingress",
                "Research Bot 定时研究代理",
                "Research Bot",
                "calendarClock",
                "hybrid",
                "管理周期性研究机器人配置、运行计划与自动研究产出。",
                ("research_bots.py", "research_bot_models.py"),
                ("/research-bots",),
            ),
            _InternalSubnodeSpec(
                "ag_execution",
                "ag_orchestrator",
                "任务执行、熔断与条件门控",
                "执行与门控",
                "shield",
                "manual_gate",
                "校验前置就绪度与条件表达式，执行尝试分发、循环熔断与历史留痕。",
                (
                    "service_parts/execution.py",
                    "attempt_dispatcher.py",
                    "attempt_history.py",
                    "conditions.py",
                    "readiness.py",
                ),
            ),
            _InternalSubnodeSpec(
                "ag_service",
                "ag_orchestrator",
                "自动化总控与定时调度引擎",
                "总控调度",
                "cpu",
                "hybrid",
                "统筹订阅规则、Cron 定时计划与自动化作业生命周期状态机。",
                (
                    "automation/service.py",
                    "service_parts/scheduling.py",
                    "automation/schedule.py",
                    "service_parts/_common.py",
                    "service_parts/__init__.py",
                ),
            ),
            _InternalSubnodeSpec(
                "ag_correction",
                "ag_event_window",
                "更正时间窗与重放保护",
                "更正窗口",
                "lock",
                "manual_gate",
                "在数据更正窗口内冻结自动化外发，避免基于待修正数据重复触发。",
                ("correction_window.py",),
            ),
            _InternalSubnodeSpec(
                "ag_events",
                "ag_event_window",
                "系统事件总线与交接草稿",
                "事件与交接",
                "radar",
                "auto",
                "分发入库、分析与提醒订阅事件，并生成面向人工复核的交接草稿。",
                ("automation/events.py", "automation/drafts.py", "automation/handoff.py"),
            ),
            _InternalSubnodeSpec(
                "ag_delivery",
                "ag_channels",
                "多渠道通知与传输适配",
                "传输与渠道",
                "plug",
                "hybrid",
                "封装飞书、企微、钉钉及 Webhook 签名通道与重试传输协议。",
                (
                    "service_parts/delivery.py",
                    "automation/delivery.py",
                    "automation/channels.py",
                    "automation/transport.py",
                ),
            ),
            _InternalSubnodeSpec(
                "ag_models",
                "ag_channels",
                "调度契约模型与状态迁移",
                "模型与迁移",
                "database",
                "auto",
                "定义自动化事件、订阅与计划数据结构并处理历史状态迁移。",
                ("automation/models.py", "service_parts/migration.py"),
            ),
        ),
        canonical_edges=(
            ("ag_models", "ag_service", "dataflow", "持久化调度计划、订阅与迁移状态"),
            ("ag_events", "ag_service", "dataflow", "系统事件匹配并触发对应工作流"),
            ("ag_correction", "ag_execution", "dataflow", "更正时间窗内拦截高风险自动执行"),
            ("ag_service", "ag_execution", "dataflow", "按周期与条件分派具体执行尝试"),
            ("ag_execution", "ag_delivery", "dataflow", "审批放行结果推入多通道通知"),
            ("ag_delivery", "ag_service", "dataflow", "通道投递回执写回运行台账"),
            ("ag_service", "ag_routes", "dataflow", "暴露自动化任务与运行状态接口"),
            ("ag_service", "ag_bots", "dataflow", "驱动 Research Bot 定时研究执行"),
        ),
        fallback_subnode_id="ag_service",
    ),
    # L2 · 工具级 DataHub RSI 引擎
    "rsi_datahub": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "rd_ingress", "M4", "RSI 监控与审批路由层", "状态遥测 · 提案列表 · 人工审批入口", 1
            ),
            _StageSpec(
                "rd_orchestrator",
                "M3",
                "RSI 周期编排与摩擦诊断层",
                "RSI 总控服务 · 摩擦事件聚类诊断",
                2,
            ),
            _StageSpec(
                "rd_verifier", "M2", "沙箱重放与脱敏验证层", "提案回放验证器 · 脱敏契约模型", 3
            ),
            _StageSpec(
                "rd_storage", "M1", "摩擦遥测与演化规则库", "RSI SQLite 持久化与生效规则表", 4
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "rd_routes",
                "rd_ingress",
                "工具级 RSI 路由与审批入口",
                "RSI 路由",
                "send",
                "hybrid",
                "暴露摩擦率遥测、演化周期触发、提案查询与人工批准/驳回端点。",
                ("datahub/rsi_routes.py", "datahub/rsi/__init__.py"),
                ("/datahub/rsi",),
            ),
            _InternalSubnodeSpec(
                "rd_service",
                "rd_orchestrator",
                "RSI 闭环总控与规则回写",
                "RSI 总控",
                "zap",
                "auto",
                "统筹采样、诊断、验证与低风险参数/路由补丁自动激活回写。",
                ("datahub/rsi/service.py",),
            ),
            _InternalSubnodeSpec(
                "rd_diagnoser",
                "rd_orchestrator",
                "工具摩擦聚类与修复提案",
                "摩擦诊断器",
                "radar",
                "auto",
                "聚合高频报错、超时与参数漂移事件，自动生成可验证修复提案。",
                ("datahub/rsi/diagnoser.py",),
            ),
            _InternalSubnodeSpec(
                "rd_verifier_core",
                "rd_verifier",
                "沙箱重放与灰度验证门",
                "重放验证器",
                "shield",
                "auto",
                "在隔离重放中校验修复提案前后成功率与无回归约束。",
                ("datahub/rsi/verifier.py",),
            ),
            _InternalSubnodeSpec(
                "rd_models",
                "rd_verifier",
                "脱敏契约与提案状态模型",
                "脱敏与模型",
                "code",
                "auto",
                "定义摩擦事件、验证报告与提案状态模型，并执行敏感参数脱敏。",
                ("datahub/rsi/models.py",),
            ),
            _InternalSubnodeSpec(
                "rd_store",
                "rd_storage",
                "摩擦遥测与规则演化库",
                "演化规则库",
                "database",
                "auto",
                "持久化工具调用摩擦日志、候选提案记录与已激活路由覆盖规则。",
                ("datahub/rsi/store.py",),
            ),
        ),
        canonical_edges=(
            ("rd_store", "rd_diagnoser", "dataflow", "读取近期高频报错与超时摩擦样本"),
            ("rd_models", "rd_diagnoser", "dataflow", "脱敏清洗参数并构造提案契约"),
            ("rd_diagnoser", "rd_verifier_core", "dataflow", "候选参数/路由修复提案进入重放验证"),
            ("rd_verifier_core", "rd_service", "dataflow", "输出灰度验证报告与风险评级"),
            ("rd_service", "rd_store", "rsi_feedback", "低风险规则自动回写生效并持续观测"),
            ("rd_service", "rd_routes", "dataflow", "汇总摩擦率、生效规则与待审队列"),
            ("rd_routes", "rd_service", "rsi_feedback", "人工审批高风险提案触发规则更新"),
        ),
        fallback_subnode_id="rd_service",
    ),
    # L3 · Logic OS 逻辑底座
    "logic_os": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "lo_ingress",
                "M4",
                "逻辑、框架与档案路由层",
                "Logic 路由 · 宏观框架路由 · 标的档案/信号路由",
                1,
            ),
            _StageSpec(
                "lo_engine",
                "M3",
                "裁决、四源雷达与归因核心",
                "逻辑总控 · 今日裁决 · 四源共识迁移雷达",
                2,
            ),
            _StageSpec(
                "lo_intake_fw",
                "M2",
                "主线投料、宏观框架与档案扫描",
                "主张拆解投料 · 黄金/美元框架 · 标的双向扫描",
                3,
            ),
            _StageSpec(
                "lo_storage",
                "M1",
                "Logic 8 表与 PIT 桥接底座",
                "logic.sqlite3 8 表 · 档案库 · PIT 数据桥",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "lo_routes",
                "lo_ingress",
                "Logic OS / 框架 / 档案路由",
                "统一路由入口",
                "send",
                "hybrid",
                "暴露主线脉冲、今日裁决、四源雷达、宏观框架与标的双向档案端点。",
                (
                    "logic/routes.py",
                    "frameworks/routes.py",
                    "dossiers/routes.py",
                    "dossier_signal_routes.py",
                    "logic/__init__.py",
                    "frameworks/__init__.py",
                ),
                ("/logic", "/frameworks", "/dossiers"),
            ),
            _InternalSubnodeSpec(
                "lo_radar_attr",
                "lo_engine",
                "四源共识迁移雷达与归因",
                "共识雷达",
                "radar",
                "auto",
                "追踪快讯/研报/盘面/宏观四源观点迁移轨迹并计算主线驱动归因。",
                ("logic/radar_engine.py", "logic/attribution_engine.py"),
            ),
            _InternalSubnodeSpec(
                "lo_service_adj",
                "lo_engine",
                "逻辑总控与今日裁决引擎",
                "总控与裁决",
                "network",
                "hybrid",
                "统筹投资主线、标的映射与冲突证据裁决，输出每日逻辑脉冲结论。",
                ("logic/service.py", "logic/adjudication.py", "logic/models.py"),
            ),
            _InternalSubnodeSpec(
                "lo_intake",
                "lo_intake_fw",
                "资讯主张投料与解析引擎",
                "投料与解析",
                "spark",
                "auto",
                "从实时快讯与外部输入抽取结构化投资主张、正反论据与实体关联。",
                ("logic/intake_engine.py", "logic/intake_parser.py", "logic/discovery_claims.py"),
            ),
            _InternalSubnodeSpec(
                "lo_pit_bridge",
                "lo_storage",
                "Logic-PIT 时点数据桥接",
                "PIT 桥接",
                "plug",
                "auto",
                "桥接本地 PIT 湖与 DataHub 行情因子，为主线与标的提供时点实证。",
                ("logic/pit_bridge.py",),
            ),
            _InternalSubnodeSpec(
                "lo_storage_core",
                "lo_storage",
                "Logic 8 表与框架档案持久化",
                "逻辑状态库",
                "database",
                "auto",
                "维护账号独立 logic.sqlite3（8 表）、框架状态与标的档案持久化。",
                (
                    "logic/storage",
                    "dossiers/storage.py",
                    "frameworks/storage.py",
                    "frameworks/dollar/store.py",
                    "frameworks/goldar/store.py",
                    "frameworks/embedded/store.py",
                ),
            ),
            _InternalSubnodeSpec(
                "lo_frameworks",
                "lo_intake_fw",
                "宏观逻辑框架引擎 (黄金/美元)",
                "宏观框架",
                "globe",
                "auto",
                "运行黄金、美元及内嵌宏观框架采集器、实时图表与调度刷新。",
                ("frameworks/",),
            ),
            _InternalSubnodeSpec(
                "lo_dossiers",
                "lo_intake_fw",
                "标的双向档案与信号扫描",
                "标的档案扫描",
                "candles",
                "auto",
                "维护主观逻辑与量化信号的双向标的档案，定时扫描异动并加锁保护。",
                ("dossiers/",),
            ),
        ),
        canonical_edges=(
            ("lo_storage_core", "lo_intake", "dataflow", "读写主张来源与主线实体映射"),
            ("lo_pit_bridge", "lo_frameworks", "dataflow", "注入实时宏观与市场时点序列"),
            ("lo_pit_bridge", "lo_dossiers", "dataflow", "同步资产估值与量价共振特征"),
            ("lo_intake", "lo_radar_attr", "dataflow", "新投料主张触发四源共识迁移计算"),
            ("lo_frameworks", "lo_radar_attr", "dataflow", "宏观框架信号汇入四源共识雷达"),
            ("lo_dossiers", "lo_service_adj", "dataflow", "标的异动与信号扫描汇入裁决"),
            ("lo_radar_attr", "lo_service_adj", "dataflow", "共识迁移与归因摘要驱动今日裁决"),
            ("lo_service_adj", "lo_routes", "dataflow", "输出主线脉冲、裁决与档案视图"),
        ),
        fallback_subnode_id="lo_service_adj",
    ),
    # L3 · FinGPT / Harness 编排
    "fingpt": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "fg_ingress",
                "M4",
                "会话、流式与导出路由层",
                "Harness 路由 · Claw 路由 · 联动与导出接口",
                1,
            ),
            _StageSpec(
                "fg_orchestrator",
                "M3",
                "多底座编排与交叉复核核心",
                "会话编排器 · 回合流式分发 · 子代理与复核",
                2,
            ),
            _StageSpec(
                "fg_context",
                "M2",
                "工具桥接、上下文与图表渲染层",
                "MCP 工具桥 · 提及引用 · 多标的对比与导出",
                3,
            ),
            _StageSpec(
                "fg_adapters",
                "M1",
                "多模型底座适配器与轨迹存储",
                "Codex/Claude/ACP/DSH 适配器 · 注册与会话库",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "fg_routes",
                "fg_ingress",
                "FinGPT / Claw / 联动导出路由",
                "会话与导出路由",
                "send",
                "hybrid",
                "暴露对话流式推流、底座注册查询、跨模块联动与多格式导出端点。",
                (
                    "fingpt_harness/routes.py",
                    "linkage_routes.py",
                    "export_routes.py",
                    "harness_registry/routes.py",
                    "claw_routes.py",
                    "fingpt_harness/__init__.py",
                    "harness_registry/__init__.py",
                ),
                ("/fingpt-harness", "/harness", "/sessions", "/claw"),
            ),
            _InternalSubnodeSpec(
                "fg_collab_review",
                "fg_orchestrator",
                "子代理协同与多底座交叉复核",
                "协同与复核",
                "spark",
                "hybrid",
                "调度子代理并行深研，执行跨模型交叉复核与多底座路由解析。",
                ("subagents.py", "collaboration.py", "cross_review.py", "harness_resolution.py"),
            ),
            _InternalSubnodeSpec(
                "fg_orchestrator_core",
                "fg_orchestrator",
                "核心会话编排与回合流式分发",
                "会话编排器",
                "chat",
                "hybrid",
                "管理深度研究回合分发、交错时间线事件总线、分支重跑与续接交接。",
                (
                    "fingpt_harness/orchestrator.py",
                    "turn_dispatch.py",
                    "turn_streaming.py",
                    "branch_rerun.py",
                    "resume_handoff.py",
                    "fingpt_harness/event_bus.py",
                    "fingpt_harness/events.py",
                    "service.py",
                ),
            ),
            _InternalSubnodeSpec(
                "fg_tools_ctx",
                "fg_context",
                "MCP 工具桥、提及引用与 Prompt",
                "工具与上下文",
                "plug",
                "auto",
                "装配 @ 提及对象、可追溯引用、Prompt 拼装、研究笔记与 MCP 工具调用。",
                (
                    "fingpt_harness/mcp_bridge.py",
                    "mentions.py",
                    "citations.py",
                    "prompt_builder.py",
                    "library_picker.py",
                    "linkages.py",
                    "notes.py",
                    "multi_asset_directory.py",
                ),
            ),
            _InternalSubnodeSpec(
                "fg_compare_charts",
                "fg_context",
                "多标的对比与图表/文档渲染",
                "对比与导出",
                "document",
                "auto",
                "预取多标的对比指标，生成图表规格、表格预览与 PDF/DOCX/ZIP 导出。",
                (
                    "compare_",
                    "chart_spec.py",
                    "chart_renderer.py",
                    "spreadsheet_preview.py",
                    "file_preview.py",
                    "exporters.py",
                    "export_parts/",
                ),
            ),
            _InternalSubnodeSpec(
                "fg_adapters_core",
                "fg_adapters",
                "多底座 CLI / ACP / DSH 适配器",
                "底座适配器",
                "cpu",
                "hybrid",
                "统一封装 Codex、Claude Code、Antigravity、ACP 与外置 DSH 执行协议。",
                ("fingpt_harness/adapters/",),
            ),
            _InternalSubnodeSpec(
                "fg_registry_store",
                "fg_adapters",
                "底座发现注册、项目与轨迹存储",
                "注册与轨迹库",
                "database",
                "auto",
                "自动发现本机可用 AI 底座，持久化会话轨迹、工作区产物与 Claw 项目。",
                (
                    "harness_registry/",
                    "history_store.py",
                    "fingpt_harness/workspace.py",
                    "claw_projects.py",
                ),
            ),
        ),
        canonical_edges=(
            ("fg_registry_store", "fg_adapters_core", "dataflow", "发现可用底座配置并实例化适配器"),
            (
                "fg_adapters_core",
                "fg_orchestrator_core",
                "dataflow",
                "多模型流式输出与工具调用回传",
            ),
            (
                "fg_registry_store",
                "fg_orchestrator_core",
                "dataflow",
                "读写会话轨迹、工作区与 Claw 项目",
            ),
            ("fg_tools_ctx", "fg_orchestrator_core", "dataflow", "注入提及上下文、引用与 MCP 工具"),
            (
                "fg_compare_charts",
                "fg_orchestrator_core",
                "dataflow",
                "多标的预取指标与图表规格渲染",
            ),
            ("fg_orchestrator_core", "fg_collab_review", "dataflow", "分派子代理与跨底座交叉复核"),
            ("fg_collab_review", "fg_routes", "dataflow", "输出复核结论与分支重跑事件"),
            ("fg_orchestrator_core", "fg_routes", "dataflow", "SSE 推流交错时间线与导出文件"),
        ),
        fallback_subnode_id="fg_orchestrator_core",
    ),
    # L3 · 能力中心与 Specialist
    "capabilities": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "cp_ingress",
                "M4",
                "能力、Specialist 与插件路由层",
                "能力目录路由 · 专家矩阵路由 · 插件治理路由",
                1,
            ),
            _StageSpec(
                "cp_orchestrator",
                "M3",
                "买方投委会与能力目录编排层",
                "Specialist 路由 · 179 项技能目录 · 研究所方法",
                2,
            ),
            _StageSpec(
                "cp_skills",
                "M2",
                "原子研究技能与插件沙箱层",
                "财报/研报/PDF 原子技能 · 受控插件沙箱",
                3,
            ),
            _StageSpec(
                "cp_registry",
                "M1",
                "能力包契约、种子与账本底座",
                "不可变包校验 · 专家账本 · 研究湖存储适配",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "cp_routes",
                "cp_ingress",
                "能力 / 专家 / 插件 HTTP 路由",
                "能力与插件路由",
                "send",
                "auto",
                "暴露能力目录查询、买方专家路由调用与沙箱插件生命周期接口。",
                (
                    "capabilities/routes.py",
                    "specialists/routes.py",
                    "plugin_routes.py",
                    "capabilities/__init__.py",
                    "specialists/__init__.py",
                    "plugins/__init__.py",
                    "research_skills/__init__.py",
                ),
                ("/capabilities", "/specialists", "/plugins"),
            ),
            _InternalSubnodeSpec(
                "cp_ledger_store",
                "cp_registry",
                "专家账本与研究湖存储适配",
                "账本与适配",
                "database",
                "auto",
                "维护 Specialist 角色执行账本并统一适配 PIT 研究湖存储读写。",
                ("specialists/ledger.py", "unified_store_adapter.py"),
            ),
            _InternalSubnodeSpec(
                "cp_specialists",
                "cp_orchestrator",
                "买方 Specialist 路由与证据体系",
                "Specialist 路由",
                "network",
                "auto",
                "根据研究问题路由至对应买方投委会专家角色并校验决策证据链。",
                ("specialists/",),
            ),
            _InternalSubnodeSpec(
                "cp_catalog",
                "cp_orchestrator",
                "能力目录、发布与研究所方法论",
                "目录与方法论",
                "grid",
                "auto",
                "管理 179 项原子 Skill 清单、版本比对、发布校验与研究所方法体系。",
                (
                    "capabilities/catalog",
                    "capabilities/institute.py",
                    "capabilities/methods.py",
                    "capabilities/discovery.py",
                    "capabilities/tools.py",
                ),
            ),
            _InternalSubnodeSpec(
                "cp_skills_exec",
                "cp_skills",
                "原子研究技能与文档入库管线",
                "研究技能管线",
                "spark",
                "auto",
                "执行研报解析、MinerU PDF/纪要入库、历史财务、威科夫与大师框架技能。",
                ("research_skills/",),
            ),
            _InternalSubnodeSpec(
                "cp_plugins",
                "cp_skills",
                "受控插件运行时与沙箱执行器",
                "插件沙箱",
                "plug",
                "hybrid",
                "隔离运行第三方插件包，执行 MCP 策略约束、验真证明与受控重启。",
                ("plugins/",),
            ),
            _InternalSubnodeSpec(
                "cp_packages",
                "cp_registry",
                "不可变能力包契约与迁移校验",
                "包契约与策略",
                "shield",
                "auto",
                "定义内置能力种子、导入安全策略、依赖等价校验与不可变结果契约。",
                (
                    "capabilities/packages.py",
                    "capabilities/pack_",
                    "scenario_method_packages.py",
                    "capabilities/models.py",
                    "capabilities/seeds.py",
                ),
            ),
        ),
        canonical_edges=(
            ("cp_ledger_store", "cp_specialists", "dataflow", "读取专家角色账本与历史记录"),
            ("cp_ledger_store", "cp_skills_exec", "dataflow", "统一适配 PIT 研究湖与知识仓"),
            ("cp_packages", "cp_catalog", "dataflow", "校验不可变版本包与依赖等价性"),
            ("cp_plugins", "cp_catalog", "dataflow", "受控插件能力注册与 MCP 策略"),
            ("cp_skills_exec", "cp_specialists", "dataflow", "为投委会专家装配原子研究技能"),
            ("cp_catalog", "cp_routes", "dataflow", "输出 179 项技能目录与版本对比"),
            ("cp_specialists", "cp_routes", "dataflow", "返回专家路由矩阵与证据清单"),
        ),
        fallback_subnode_id="cp_catalog",
    ),
    # L4 · 市场全景与广度
    "market": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "mk_ingress",
                "M4",
                "市场全景与评分路由层",
                "大盘全景路由 · 广度评分与简报推送路由",
                1,
            ),
            _StageSpec(
                "mk_service",
                "M3",
                "市场总览与评分编排层",
                "三地市场总控 · 评分服务 · 适用性配置",
                2,
            ),
            _StageSpec(
                "mk_scoring",
                "M2",
                "多维广度矩阵与证据引擎",
                "广度评分引擎 · 观测矩阵 · 初始证据采集",
                3,
            ),
            _StageSpec(
                "mk_inputs",
                "M1",
                "指数目录与原生输入契约层",
                "全球指数目录 · 原生因子输入 · 评分契约",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "mk_routes",
                "mk_ingress",
                "市场全景与评分 HTTP 路由",
                "市场路由",
                "send",
                "auto",
                "暴露三地大盘总览、组合就绪度、湖锚点与广度评分运行查询端点。",
                ("market_routes.py", "market_scoring/routes.py", "market_scoring/__init__.py"),
                ("/market",),
            ),
            _InternalSubnodeSpec(
                "mk_overview",
                "mk_service",
                "三地市场全景与资金广度总控",
                "全景总控",
                "globe",
                "auto",
                "聚合 A/港/美主要指数、全市场排名、板块资金情绪与简报推送投影。",
                ("market_service.py",),
            ),
            _InternalSubnodeSpec(
                "mk_score_svc",
                "mk_service",
                "广度评分编排与适用性配置",
                "评分编排",
                "cpu",
                "auto",
                "按市场配置 Profile 与适用性规则编排多维广度打分任务。",
                ("market_scoring/service.py", "applicability.py", "profiles.py"),
            ),
            _InternalSubnodeSpec(
                "mk_score_engine",
                "mk_scoring",
                "广度评分引擎与信号矩阵",
                "评分矩阵引擎",
                "radar",
                "auto",
                "计算跨市场宽度得分、流式观测信号并验证评分矩阵一致性。",
                ("market_scoring/engine.py", "market_scoring/matrix.py"),
            ),
            _InternalSubnodeSpec(
                "mk_evidence",
                "mk_scoring",
                "市场初始证据收集与回执",
                "初始证据",
                "document",
                "auto",
                "采集并保存市场广度评分所需的原始来源证据快照与时间戳。",
                ("initial_evidence.py",),
            ),
            _InternalSubnodeSpec(
                "mk_catalog_inputs",
                "mk_inputs",
                "全球指数目录与原生输入契约",
                "指数与契约",
                "database",
                "auto",
                "维护公开/全球核心指数目录、原生事件投影与评分上下文契约。",
                ("market_indices.py", "native_inputs.py", "market_scoring/contracts.py"),
            ),
        ),
        canonical_edges=(
            ("mk_catalog_inputs", "mk_evidence", "dataflow", "原生因子快照与基准指数映射"),
            ("mk_catalog_inputs", "mk_score_engine", "dataflow", "三地指数与评分上下文契约"),
            ("mk_evidence", "mk_score_engine", "dataflow", "结构化观测证据输入评分矩阵"),
            ("mk_score_engine", "mk_score_svc", "dataflow", "广度得分与信号流交由编排裁剪"),
            ("mk_catalog_inputs", "mk_overview", "dataflow", "三地核心指数与板块基准目录"),
            ("mk_score_svc", "mk_routes", "dataflow", "输出广度评分与证据预览"),
            ("mk_overview", "mk_routes", "dataflow", "响应大盘全景、组合就绪度与简报"),
        ),
        fallback_subnode_id="mk_overview",
    ),
    # L4 · 资产自选与 F9 共振
    "assets": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "as_ingress",
                "M4",
                "自选与终端路由入口层",
                "资产 HTTP 路由 · 观察点与图表偏好接口",
                1,
            ),
            _StageSpec(
                "as_workspace",
                "M3",
                "自选工作区与 F9 研究聚合层",
                "自选工作区编排 · F9 7 维研究包",
                2,
            ),
            _StageSpec(
                "as_market_data",
                "M2",
                "多周期 K 线、分时与筹码引擎",
                "日线归并 · 分钟 K 线与筹码 · 盘中分时",
                3,
            ),
            _StageSpec(
                "as_directory",
                "M1",
                "跨市场资产目录与历史同步层",
                "A/港/美标的检索目录 · 异步历史补数任务",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "as_routes",
                "as_ingress",
                "资产终端与自选 HTTP 路由",
                "资产路由",
                "send",
                "auto",
                "暴露自选股管理、分组排序、K 线加载、图表偏好与 F9 洞察接口。",
                ("asset_routes.py",),
                ("/assets", "/asset-"),
            ),
            _InternalSubnodeSpec(
                "as_workspace_core",
                "as_workspace",
                "自选工作区与组合编排",
                "自选工作区",
                "candles",
                "auto",
                "管理多市场自选终端状态、观察点配置与实时行情快照拼接。",
                ("asset_workspace.py",),
            ),
            _InternalSubnodeSpec(
                "as_f9_research",
                "as_workspace",
                "资产 F9 证据包与深度研究",
                "F9 深度研究",
                "spark",
                "auto",
                "组装个股 7 维 PIT 共振、估值锚定、关联关系与可验证研究材料包。",
                ("asset_research.py",),
            ),
            _InternalSubnodeSpec(
                "as_kline_intraday",
                "as_market_data",
                "日/分/分时 K 线与筹码投影",
                "K 线与分时",
                "table",
                "auto",
                "标准化日线合并、分钟级 K 线、筹码分布重基准与盘中分时序列。",
                ("asset_history.py", "asset_minute_k.py", "asset_intraday.py"),
            ),
            _InternalSubnodeSpec(
                "as_directory_core",
                "as_directory",
                "多市场标的目录与拼音检索",
                "跨市场目录",
                "globe",
                "auto",
                "维护 A/港/美全市场标的索引、拼音首字母检索与国金目录对齐。",
                ("asset_directory.py", "asset_global_directory.py"),
            ),
            _InternalSubnodeSpec(
                "as_history_jobs",
                "as_directory",
                "异步历史行情补拉任务队列",
                "历史补数任务",
                "database",
                "auto",
                "后台分片回补多周期历史行情与自选缓存快照，保证终端流畅响应。",
                ("asset_history_jobs.py",),
            ),
        ),
        canonical_edges=(
            ("as_directory_core", "as_workspace_core", "dataflow", "多市场标的标准化识别与检索"),
            ("as_history_jobs", "as_kline_intraday", "dataflow", "异步补齐长周期历史与分时底稿"),
            (
                "as_kline_intraday",
                "as_workspace_core",
                "dataflow",
                "日/分/分时行情与筹码重基准投影",
            ),
            ("as_kline_intraday", "as_f9_research", "dataflow", "量价快照与估值锚定组装 F9 研究包"),
            ("as_f9_research", "as_routes", "dataflow", "返回 7 维共振与研究材料预览"),
            ("as_workspace_core", "as_routes", "dataflow", "响应自选分组、排序与图表偏好"),
        ),
        fallback_subnode_id="as_workspace_core",
    ),
    # L4 · 实时情报与财经日历
    "intel": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "in_ingress",
                "M4",
                "情报、热点与日历路由层",
                "Discovery 路由 · 热点/AI 资讯 · 事件研究路由",
                1,
            ),
            _StageSpec(
                "in_intelligence",
                "M3",
                "新闻聚类、热点洞察与事件研究",
                "快讯聚类翻译 · 热点洞察交接 · 事件预测回测",
                2,
            ),
            _StageSpec(
                "in_calendar",
                "M2",
                "财经日历、时间线与研报观点",
                "宏观日历洞察 · 事件时间线调度 · 观点追踪",
                3,
            ),
            _StageSpec(
                "in_sources",
                "M1",
                "27 路快讯源、抓取器与证据库",
                "多路快讯/日历采集 · 事件 SQLite 与证据保全",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "in_routes",
                "in_ingress",
                "情报发现、热点与事件路由",
                "情报路由",
                "send",
                "auto",
                "暴露 27 路快讯流、AI 热点、财经日历与事件研究分析 HTTP 端点。",
                (
                    "discovery/routes.py",
                    "hot_routes.py",
                    "aihot_routes.py",
                    "ai_news_routes.py",
                    "event_timeline/routes.py",
                    "event_studies/routes.py",
                    "discovery/__init__.py",
                    "event_studies/__init__.py",
                    "discovery/news_parts/__init__.py",
                ),
                ("/discovery", "/events", "/event-", "/ai-news", "/aihot", "/hot"),
            ),
            _InternalSubnodeSpec(
                "in_news_center",
                "in_intelligence",
                "实时快讯中心、聚类与翻译",
                "快讯与聚类",
                "radar",
                "auto",
                "聚合多路财经快讯，执行去重聚类、上下文匹配与中英双语翻译。",
                (
                    "discovery/news_center.py",
                    "discovery/news.py",
                    "discovery/news_parts/",
                    "discovery/service.py",
                    "ai_news_service.py",
                ),
            ),
            _InternalSubnodeSpec(
                "in_hot_insights",
                "in_intelligence",
                "热点情报洞察与跨模块交接",
                "热点洞察",
                "spark",
                "auto",
                "提炼市场热点脉络与研报摘要，支持一键交接预填 FinGPT 与周期报告。",
                (
                    "hot_insights.py",
                    "hot_service.py",
                    "hot_handoff.py",
                    "hot_documents.py",
                    "hot_results.py",
                    "hot_periodic_report.py",
                    "aihot_content.py",
                    "aihot_media.py",
                    "discovery/handoff.py",
                    "research_insights.py",
                ),
            ),
            _InternalSubnodeSpec(
                "in_event_studies",
                "in_intelligence",
                "事件驱动研究、回测与预测",
                "事件研究",
                "flask",
                "auto",
                "对宏观/业绩/政策事件开展历史回测、统计验证与收益分布预测。",
                ("event_studies/",),
            ),
            _InternalSubnodeSpec(
                "in_calendar_opinions",
                "in_calendar",
                "财经日历洞察与研报观点追踪",
                "日历与观点",
                "calendarClock",
                "auto",
                "关联宏观经济日历预期差、机构研报观点与标的候选池追踪。",
                (
                    "calendar_insights.py",
                    "discovery/opinions.py",
                    "discovery/tracking.py",
                    "discovery/reading.py",
                    "discovery/candidates.py",
                    "discovery/models.py",
                ),
            ),
            _InternalSubnodeSpec(
                "in_evidence_store",
                "in_sources",
                "事件 SQLite 与证据原文保全",
                "事件证据库",
                "database",
                "auto",
                "持久化事件时间线记录、原始网页/公告证据快照与不可变归档。",
                (
                    "event_timeline/storage.py",
                    "event_timeline/preservation.py",
                    "event_timeline/evidence.py",
                ),
            ),
            _InternalSubnodeSpec(
                "in_sources_fetch",
                "in_sources",
                "27 路快讯、美联储与日历采集源",
                "多源采集器",
                "globe",
                "auto",
                "对接海内外财经快讯源、美联储声明、远端热点流与交易所日历源。",
                (
                    "calendar_sources.py",
                    "discovery/sources.py",
                    "discovery/fed.py",
                    "aihot_remote.py",
                    "event_timeline/sources.py",
                ),
            ),
            _InternalSubnodeSpec(
                "in_timeline_sched",
                "in_calendar",
                "事件时间线调度与相关性排序",
                "事件时间线",
                "cpu",
                "auto",
                "定时刷新交易所/宏观日程批次并按持仓与主题相关性加权排序。",
                ("event_timeline/",),
            ),
        ),
        canonical_edges=(
            ("in_sources_fetch", "in_news_center", "dataflow", "27 路快讯抓取、聚类与双语翻译"),
            ("in_sources_fetch", "in_timeline_sched", "dataflow", "交易所日历与宏观日程定时入列"),
            ("in_evidence_store", "in_timeline_sched", "dataflow", "持久化事件时间线与原文证据"),
            (
                "in_timeline_sched",
                "in_calendar_opinions",
                "dataflow",
                "高相关日程与研报观点联动追踪",
            ),
            ("in_timeline_sched", "in_event_studies", "dataflow", "历史同类事件样本送入回测检验"),
            ("in_news_center", "in_hot_insights", "dataflow", "热点簇提炼洞察并预填 FinGPT"),
            ("in_calendar_opinions", "in_routes", "dataflow", "输出财经日历与观点追踪视图"),
            ("in_hot_insights", "in_routes", "dataflow", "返回热点洞察与周期情报摘要"),
            ("in_event_studies", "in_routes", "dataflow", "输出事件预测与历史胜率统计"),
        ),
        fallback_subnode_id="in_news_center",
    ),
    # L4 · 策略四席与实证模拟
    "strategy": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "st_ingress",
                "M4",
                "四席驾驶舱与分析路由层",
                "PIT 四席路由 · 归因分析路由 · 组合决策路由",
                1,
            ),
            _StageSpec(
                "st_decision",
                "M3",
                "组合决策、风控与实验引擎层",
                "持仓风控决策引擎 · T-1 ETF 择时实验",
                2,
            ),
            _StageSpec(
                "st_analytics",
                "M2",
                "滚动归因、因子与回撤计算层",
                "评分重放对比 · 因子/ROE/盈利修正与回撤",
                3,
            ),
            _StageSpec(
                "st_storage", "M1", "决策模型、血缘与持久化层", "组合状态库 · 分析目录与数据血缘", 4
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "st_routes",
                "st_ingress",
                "四席驾驶舱与归因 HTTP 路由",
                "策略路由",
                "send",
                "hybrid",
                "暴露宏观配置、框架轮动、持仓决策与多维滚动归因分析 API。",
                (
                    "pit_cockpit_routes.py",
                    "analytics_routes.py",
                    "portfolio_decisions/routes.py",
                    "portfolio_decisions/__init__.py",
                ),
                ("/pit-cockpit", "/strategy-experiments", "/portfolio-decisions", "/analytics"),
            ),
            _InternalSubnodeSpec(
                "st_portfolio_engine",
                "st_decision",
                "持仓风控与组合决策引擎",
                "组合决策引擎",
                "shield",
                "hybrid",
                "综合宏观土壤、仓位纪律与风控约束生成调仓决策与组合日志。",
                ("portfolio_decisions/engine.py",),
            ),
            _InternalSubnodeSpec(
                "st_experiments",
                "st_decision",
                "T-1 ETF 择时与策略实验引擎",
                "实证实验引擎",
                "flask",
                "auto",
                "在只读 PIT 湖上运行严格无未来函数的 T-1 ETF 轮动与择时模拟。",
                ("strategy_experiments.py",),
            ),
            _InternalSubnodeSpec(
                "st_score_replay",
                "st_analytics",
                "历史评分重放与对比归因",
                "评分重放对比",
                "radar",
                "auto",
                "支持历史打分逐期重放、多实验方案对比、样本切分与试验统计。",
                (
                    "analytics_score_replay.py",
                    "analytics_scores.py",
                    "analytics_comparison.py",
                    "analytics_trials.py",
                    "analytics_splits.py",
                ),
            ),
            _InternalSubnodeSpec(
                "st_factor_nav",
                "st_analytics",
                "因子、ROE、净值与回撤分析",
                "因子与回撤",
                "table",
                "auto",
                "计算多因子暴露、ROE 质量、盈利预期修正、净值曲线与最大回撤。",
                (
                    "analytics_factors.py",
                    "analytics_roe.py",
                    "analytics_impact.py",
                    "analytics_revisions.py",
                    "analytics_navhistory.py",
                    "analytics_drawdown.py",
                    "analytics_history.py",
                ),
            ),
            _InternalSubnodeSpec(
                "st_store_lineage",
                "st_storage",
                "决策状态库与数据血缘目录",
                "状态库与血缘",
                "database",
                "auto",
                "持久化组合决策模型与台账，并记录分析指标的数据血缘目录。",
                (
                    "portfolio_decisions/store.py",
                    "portfolio_decisions/models.py",
                    "analytics_catalog.py",
                    "analytics_lineage.py",
                ),
            ),
        ),
        canonical_edges=(
            ("st_store_lineage", "st_factor_nav", "dataflow", "读取策略血缘目录与历史净值"),
            ("st_store_lineage", "st_portfolio_engine", "dataflow", "加载持仓决策状态与仓位模型"),
            ("st_factor_nav", "st_score_replay", "dataflow", "因子暴露、盈利修正与回撤序列"),
            ("st_score_replay", "st_experiments", "dataflow", "样本切分与历史评分重放校验"),
            ("st_experiments", "st_portfolio_engine", "dataflow", "实证策略信号汇入组合风控裁决"),
            ("st_portfolio_engine", "st_routes", "dataflow", "输出持仓建议与四席风控指标"),
            ("st_score_replay", "st_routes", "dataflow", "响应滚动归因与对比分析面板"),
        ),
        fallback_subnode_id="st_portfolio_engine",
    ),
    # L5 · 报告工作流工厂
    "reports": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "rp_ingress",
                "M4",
                "工作流、报告与协作路由层",
                "工作流路由 · 报告接口 · 协作 ACL 权限门",
                1,
            ),
            _StageSpec(
                "rp_orchestrator",
                "M3",
                "生产调度、草稿交接与质量门",
                "运行时编排 · 代理生成 · 质量门与更正影响",
                2,
            ),
            _StageSpec(
                "rp_rendering",
                "M2",
                "模板引擎、OOXML 渲染与 Office 伴侣",
                "智能模板与占位符 · OOXML 导出 · Office 编辑",
                3,
            ),
            _StageSpec(
                "rp_sources_store",
                "M1",
                "周期数据源、证据与外发归档层",
                "研报/周报数据绑核 · 目录存储与外发追踪",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "rp_routes",
                "rp_ingress",
                "报告工作流路由与协作 ACL",
                "路由与 ACL",
                "send",
                "manual_gate",
                "暴露报告工作流、期次运行与项目接口，并强制协作角色与归属权限校验。",
                (
                    "report_workflow_routes.py",
                    "report_routes.py",
                    "collaboration_acl.py",
                    "report_workflows/owner.py",
                    "report_workflows/__init__.py",
                ),
                ("/report-workflows", "/report-runs", "/report-projects", "/reports"),
            ),
            _InternalSubnodeSpec(
                "rp_draft_quality",
                "rp_orchestrator",
                "草稿交接、质量门与更正评估",
                "质量门与更正",
                "shield",
                "manual_gate",
                "执行草稿审阅交接、数据阻塞判定、规则质检与源数据更正影响范围评估。",
                (
                    "draft_handoff.py",
                    "quality_gates.py",
                    "quality_rules_check.py",
                    "weekly_quality.py",
                    "correction_impact.py",
                    "correction_scope.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rp_orchestration",
                "rp_orchestrator",
                "报告运行时、编排与代理执行",
                "运行时编排",
                "cpu",
                "hybrid",
                "调度周期研报生产控制、外部 Harness 协作、智能刷新与执行监控。",
                (
                    "report_workflows/runtime.py",
                    "orchestration.py",
                    "report_workflows/manager.py",
                    "production_control.py",
                    "agent_executors.py",
                    "external_harness.py",
                    "periodic_refresh.py",
                    "smart_update.py",
                    "weekly_execution.py",
                    "legacy_monitoring.py",
                    "tooling.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rp_templates_ooxml",
                "rp_rendering",
                "模板包、OOXML 引擎与现代导出",
                "模板与导出",
                "document",
                "auto",
                "解析智能模板包与占位符规则，完成 OOXML/现代格式可信渲染与预览。",
                (
                    "template_packages.py",
                    "smart_templates.py",
                    "placeholder_rules.py",
                    "ooxml_engine.py",
                    "modern_export.py",
                    "document_preview.py",
                    "report_studio.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rp_office_editor",
                "rp_rendering",
                "Office 伴侣、工作簿与在线编辑",
                "Office 与工作簿",
                "table",
                "hybrid",
                "支撑 Word/Excel 伴侣联动编辑、周报工作簿刷新与审阅修订同步。",
                (
                    "office_companion.py",
                    "office_edits.py",
                    "report_workflows/editor.py",
                    "workbook.py",
                    "weekly_workbooks.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rp_data_sources",
                "rp_sources_store",
                "周期数据源、知识视图与证据绑核",
                "数据与证据绑核",
                "layers",
                "auto",
                "汇总周报与专题数据源、知识库视图及逐段可追溯证据绑核。",
                (
                    "research_sources.py",
                    "weekly_sources.py",
                    "weekly_data.py",
                    "knowledge_views.py",
                    "report_workflows/evidence.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rp_catalog_delivery",
                "rp_sources_store",
                "目录持久化、迁移与外发追踪",
                "目录与外发计划",
                "archive",
                "hybrid",
                "持久化工作流目录与模型，管理定稿外发计划、发送前检查与更正追踪。",
                (
                    "report_workflows/catalog.py",
                    "report_workflows/models.py",
                    "report_workflows/migration.py",
                    "report_workflows/delivery_",
                ),
            ),
        ),
        canonical_edges=(
            (
                "rp_data_sources",
                "rp_templates_ooxml",
                "dataflow",
                "冻结数据与知识视图绑核模板占位符",
            ),
            ("rp_catalog_delivery", "rp_orchestration", "dataflow", "读取工作流定义与历史期次状态"),
            (
                "rp_templates_ooxml",
                "rp_office_editor",
                "dataflow",
                "生成可编辑 Word/Excel 成品与预览",
            ),
            ("rp_office_editor", "rp_draft_quality", "dataflow", "人工批注修订稿提交质量门审阅"),
            (
                "rp_orchestration",
                "rp_draft_quality",
                "dataflow",
                "周期草稿进入质量规则与数据阻塞检查",
            ),
            (
                "rp_draft_quality",
                "rp_catalog_delivery",
                "dataflow",
                "审阅定稿归档并生成外发追踪计划",
            ),
            (
                "rp_draft_quality",
                "rp_routes",
                "dataflow",
                "输出 awaiting_review / blocked_data 状态",
            ),
            ("rp_orchestration", "rp_routes", "dataflow", "暴露期次运行与生产控制接口"),
        ),
        fallback_subnode_id="rp_orchestration",
    ),
    # L5 · 成果中心与通知外发
    "delivery": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "dl_ingress", "M3", "成果检索与通知追踪层", "成果中心路由 · 通知汇总与追踪评估", 1
            ),
            _StageSpec(
                "dl_builder",
                "M2",
                "交付包构建与格式编排层",
                "多格式期望校验 · 任务取消与交付封装",
                2,
            ),
            _StageSpec(
                "dl_validation",
                "M1",
                "交付内容核验与质量门禁层",
                "HTML/文件可见性校验 · 空洞内容拦截",
                3,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "dl_center",
                "dl_ingress",
                "成果中心检索与外发追踪",
                "成果与追踪",
                "send",
                "hybrid",
                "提供归档成果检索定位、通知汇总统计与渠道投递追踪状态评估。",
                ("delivery_center.py",),
                ("/delivery",),
            ),
            _InternalSubnodeSpec(
                "dl_packager",
                "dl_builder",
                "交付任务编排与多格式封装",
                "交付封装",
                "archive",
                "auto",
                "按目标格式规范组装最终交付产物并管理已接收任务取消保护。",
                ("delivery.py",),
            ),
            _InternalSubnodeSpec(
                "dl_validator",
                "dl_validation",
                "交付文件与可见内容质量校验",
                "内容质量门",
                "shield",
                "auto",
                "核验导出 HTML 与文档正文是否实质有效，拦截空白或破损交付件。",
                ("delivery_validation.py",),
            ),
        ),
        canonical_edges=(
            ("dl_validator", "dl_packager", "dataflow", "校验交付产物完整性并阻断空洞报告"),
            ("dl_packager", "dl_center", "dataflow", "多格式合格成品进入成果归档与通知队列"),
        ),
        fallback_subnode_id="dl_packager",
    ),
    # L5 · 研究级 RSI 7 步闭环
    "rsi_research": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "rr_ingress",
                "M4",
                "研究草稿、授权与总熔断入口",
                "草稿路由 · 权限授予 · 全局熔断总开关",
                1,
            ),
            _StageSpec(
                "rr_review_improve",
                "M3",
                "解读复现、独立复核与持续改进",
                "7 步总控 · 策略复现 · 独立复核 · 改进闭环",
                2,
            ),
            _StageSpec(
                "rr_backtest_sim",
                "M2",
                "策略模板、回测验证与模拟引擎",
                "策略模板 · ETF 回测 · 参数敏感性 · 模拟运行",
                3,
            ),
            _StageSpec(
                "rr_evidence_store",
                "M1",
                "数据适配、覆盖核验与状态账本",
                "数据源适配 · 证据与覆盖核验 · RSI 账本",
                4,
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "rr_routes_ctrl",
                "rr_ingress",
                "研究草稿路由、授权与熔断开关",
                "路由与总熔断",
                "shield",
                "manual_gate",
                "暴露 7 步闭环草稿路由、执行授权指派与研究级 RSI 全局熔断总控。",
                (
                    "research_draft_routes.py",
                    "research_rsi/controls.py",
                    "research_rsi/grants.py",
                    "research_rsi/assignments.py",
                    "research_rsi/__init__.py",
                ),
                ("/drafts", "/rsi", "/research-drafts"),
            ),
            _InternalSubnodeSpec(
                "rr_review_improve_core",
                "rr_review_improve",
                "独立复核与持续改进提案",
                "复核与改进",
                "radar",
                "manual_gate",
                "执行独立交叉复核、绩效归因诊断并产出下一轮策略迭代改进提案。",
                ("research_rsi/review.py", "research_rsi/improvement.py"),
            ),
            _InternalSubnodeSpec(
                "rr_service_repro",
                "rr_review_improve",
                "7 步闭环编排与策略复现",
                "闭环与复现",
                "spark",
                "hybrid",
                "统筹研报解读至策略复现的状态机推进与步骤契约流转。",
                (
                    "research_rsi/service.py",
                    "research_rsi/reproduction.py",
                    "research_rsi/contracts.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rr_simulation",
                "rr_backtest_sim",
                "样本外模拟运行与实盘对账",
                "模拟与对账",
                "candles",
                "hybrid",
                "运行样本外纸面/实盘模拟，并核验模拟账户净值与成交一致性。",
                ("research_rsi/simulation.py", "research_rsi/account_verifier.py"),
            ),
            _InternalSubnodeSpec(
                "rr_backtest",
                "rr_backtest_sim",
                "策略模板、回测构建与敏感性",
                "模板与回测",
                "flask",
                "auto",
                "提供内置策略模板、ETF 回测构建、技术指标计算与参数敏感性扫描。",
                (
                    "strategy_templates.py",
                    "etf_backtest_builder.py",
                    "research_rsi/backtest.py",
                    "param_sensitivity.py",
                    "tech_indicators.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rr_data_evidence",
                "rr_evidence_store",
                "研究数据源适配与覆盖核验",
                "数据与证据",
                "layers",
                "auto",
                "校验策略所需行情/财务数据覆盖率，冻结回测输入与过程证据包。",
                (
                    "research_rsi/sources.py",
                    "data_adapter.py",
                    "research_rsi/coverage.py",
                    "research_rsi/evidence.py",
                ),
            ),
            _InternalSubnodeSpec(
                "rr_ledger",
                "rr_evidence_store",
                "本地目录与 RSI 状态账本",
                "RSI 状态账本",
                "database",
                "auto",
                "持久化研究草稿演化账本、本地策略目录与历史验证快照。",
                ("research_rsi/ledger.py", "local_catalog.py"),
            ),
        ),
        canonical_edges=(
            ("rr_ledger", "rr_data_evidence", "dataflow", "读取本地策略目录与历史验证账本"),
            ("rr_data_evidence", "rr_backtest", "dataflow", "数据核验覆盖率达标后喂入回测"),
            ("rr_backtest", "rr_simulation", "dataflow", "通过回测与敏感性检验进入模拟运行"),
            ("rr_backtest", "rr_service_repro", "dataflow", "策略复现指标回传 7 步主流水线"),
            (
                "rr_simulation",
                "rr_review_improve_core",
                "dataflow",
                "模拟绩效与账户偏差送交独立复核",
            ),
            ("rr_service_repro", "rr_review_improve_core", "dataflow", "复现草稿提交独立复核评审"),
            (
                "rr_review_improve_core",
                "rr_backtest",
                "rsi_feedback",
                "持续改进提案反哺策略模板与参数优化",
            ),
            (
                "rr_review_improve_core",
                "rr_routes_ctrl",
                "dataflow",
                "复核结论受全局熔断开关与审批约束",
            ),
            ("rr_service_repro", "rr_routes_ctrl", "dataflow", "暴露 7 步闭环状态与人工审批接口"),
        ),
        fallback_subnode_id="rr_service_repro",
    ),
    # L5 · 系统观测与架构自省
    "operations": _ModuleInternalSpec(
        stages=(
            _StageSpec(
                "op_ingress",
                "M4",
                "应用装配与工作台入口层",
                "FastAPI 主入口 · 工作台上下文 · P3 平台路由",
                1,
            ),
            _StageSpec(
                "op_observability",
                "M3",
                "运行观测、架构自省与遥测层",
                "健康与存储观测 · 实时架构拓扑 · 运行遥测",
                2,
            ),
            _StageSpec(
                "op_p3_depth",
                "M2",
                "深度解析、能力扩展与切流控制",
                "深度知识解析 · 能力演进 · 影子对比与回退",
                3,
            ),
            _StageSpec(
                "op_scheduler", "M1", "调度路由与文档生成底座", "调度能力路由器 · 架构文档投影", 4
            ),
        ),
        subnodes=(
            _InternalSubnodeSpec(
                "op_app_entry",
                "op_ingress",
                "Web 主应用装配与工作台入口",
                "应用主入口",
                "send",
                "auto",
                "装配全局 FastAPI 路由与中间件，提供工作台数据上下文与 P3 入口。",
                ("main.py", "workbench.py", "p3_platform/routes.py", "p3_platform/__init__.py"),
                ("/workbench", "/p3"),
            ),
            _InternalSubnodeSpec(
                "op_ops_telemetry",
                "op_observability",
                "健康观测、存储清理与遥测",
                "健康与遥测",
                "gauge",
                "auto",
                "汇总服务健康、存储清理、ETag/请求追踪 ID 与 SSE 运行时心跳。",
                ("operations.py", "runtime_telemetry.py"),
                ("/operations",),
            ),
            _InternalSubnodeSpec(
                "op_topology",
                "op_observability",
                "实时架构拓扑与数据流自省",
                "架构拓扑自省",
                "network",
                "auto",
                "基于真实路由表、Python AST 导入与内存脉冲总线实时投影系统拓扑。",
                ("architecture_topology.py",),
                ("/architecture-topology", "/architecture-flow"),
            ),
            _InternalSubnodeSpec(
                "op_cutover",
                "op_p3_depth",
                "影子对比、切流交接与回退控制",
                "影子与切流",
                "shield",
                "manual_gate",
                "执行新旧链路影子比对、灰度切流交接与模块级异常回退控制。",
                ("cutover_shadow.py",),
            ),
            _InternalSubnodeSpec(
                "op_p3_depth_core",
                "op_p3_depth",
                "深度知识解析与能力演进服务",
                "P3 深度能力",
                "spark",
                "auto",
                "提供公式/OCR/ASR 深度解析、时序关系图与行业能力覆盖映射。",
                ("knowledge_depth.py", "capabilities_depth.py"),
            ),
            _InternalSubnodeSpec(
                "op_sched_docs",
                "op_scheduler",
                "调度能力路由与文档投影",
                "调度与文档",
                "book",
                "auto",
                "管理多能力调度路由器并对外提供可读取的架构与系统说明文档。",
                ("scheduler_router.py", "documentation.py"),
                ("/documentation",),
            ),
        ),
        canonical_edges=(
            ("op_sched_docs", "op_p3_depth_core", "dataflow", "调度路由策略与架构文档元数据"),
            ("op_p3_depth_core", "op_cutover", "dataflow", "深度能力输出进入影子比对验证"),
            ("op_cutover", "op_app_entry", "dataflow", "受控切流与模块级降级回退保护"),
            ("op_ops_telemetry", "op_topology", "dataflow", "实时请求追踪、健康度与 SSE 心跳"),
            ("op_ops_telemetry", "op_app_entry", "dataflow", "注册中间件并暴露服务/存储观测"),
            ("op_topology", "op_app_entry", "dataflow", "自省全站路由表与 AST 依赖拓扑"),
        ),
        fallback_subnode_id="op_ops_telemetry",
    ),
}


def _classify_module_subnode(rel_path: str, mod_spec: _ModuleInternalSpec) -> str:
    lower = rel_path.lower()
    for sub in mod_spec.subnodes:
        for tok in sub.file_tokens:
            if tok.lower() in lower:
                return sub.id
    return mod_spec.fallback_subnode_id


def _classify_module_route(
    route: dict[str, Any],
    mod_spec: _ModuleInternalSpec,
    file_to_sub: dict[str, str],
) -> str:
    endpoint_mod = str(route.get("module") or "")
    rel_mod = endpoint_mod.removeprefix("app.research_web.").replace(".", "/")
    if rel_mod in file_to_sub:
        return file_to_sub[rel_mod]
    if f"{rel_mod}/__init__" in file_to_sub:
        return file_to_sub[f"{rel_mod}/__init__"]
    path_lower = str(route.get("path") or "").lower()
    for sub in mod_spec.subnodes:
        for tok in sub.route_tokens:
            if tok.lower() in path_lower:
                return sub.id
    return mod_spec.subnodes[0].id


def _collect_extra_domain_files(
    existing_files: list[dict[str, Any]],
    extra_py_prefixes: tuple[str, ...],
) -> list[dict[str, Any]]:
    if not extra_py_prefixes:
        return list(existing_files)
    seen_paths = {item["path"] for item in existing_files}
    merged = list(existing_files)
    for prefix in extra_py_prefixes:
        target = _PACKAGE_ROOT / prefix
        candidates: list[Path] = []
        if target.is_dir():
            candidates.extend(sorted(target.rglob("*.py")))
        elif target.is_file():
            candidates.append(target)
        for p in candidates:
            if "__pycache__" in p.parts:
                continue
            rel = p.relative_to(_PACKAGE_ROOT).as_posix()
            full_path = f"app/research_web/{rel}"
            if full_path in seen_paths:
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
            merged.append({"path": full_path, "lines": lines})
            seen_paths.add(full_path)
    merged.sort(key=lambda item: -int(item["lines"]))
    return merged


def _scan_internal_ast_imports(
    domain_files: list[dict[str, Any]],
    file_to_sub: dict[str, str],
) -> tuple[Counter[tuple[str, str]], dict[str, list[str]]]:
    """Scan real Python AST imports and exported symbols across internal subnodes."""
    ast_internal_edges: Counter[tuple[str, str]] = Counter()
    symbols_by_sub: dict[str, list[str]] = defaultdict(list)

    for fitem in domain_files:
        rel = fitem["path"].removeprefix("app/research_web/")
        rel_key = rel.removesuffix(".py")
        src_sub = file_to_sub.get(rel_key)
        if not src_sub:
            continue
        abs_p = _PACKAGE_ROOT / rel
        try:
            text = abs_p.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(text, filename=rel)
        except (OSError, SyntaxError):
            continue
        if len(symbols_by_sub[src_sub]) < 8:
            for sym in _extract_top_symbols(tree, limit=4):
                if sym not in symbols_by_sub[src_sub]:
                    symbols_by_sub[src_sub].append(sym)
        seen_dsts: set[str] = set()
        for node in ast.walk(tree):
            candidates: list[str] = []
            if isinstance(node, ast.ImportFrom):
                target = _resolve_import_target(rel, node.module, node.level)
                if target == "" and node.names:
                    for alias in node.names:
                        cand = _resolve_import_target(rel, alias.name, node.level)
                        if cand:
                            candidates.append(cand)
                elif target:
                    candidates.append(target)
                    for alias in node.names:
                        if alias.name != "*":
                            candidates.append(f"{target}/{alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    cand = _resolve_import_target(rel, alias.name, 0)
                    if cand:
                        candidates.append(cand)
            for cand in candidates:
                dst_sub = file_to_sub.get(cand) or file_to_sub.get(f"{cand}/__init__")
                if dst_sub and dst_sub != src_sub:
                    seen_dsts.add(dst_sub)
        for dst_sub in seen_dsts:
            ast_internal_edges[(src_sub, dst_sub)] += 1

    return ast_internal_edges, symbols_by_sub


def _classify_datahub_subnode(rel_under_dh: str) -> str:
    lower = rel_under_dh.lower()
    for sub_id, *_rest, tokens in _DATAHUB_SUB_SPECS:
        for tok in tokens:
            if tok in lower:
                return sub_id
    if lower.startswith("providers"):
        return "dh_prov_public"
    return "dh_core"


def _classify_datahub_route(path: str, module: str) -> str:
    p = path.lower()
    m = module.lower()
    if any(k in m for k in ("governance", "rsi", "onboarding", "dq")) or any(
        k in p for k in ("/governance", "/rsi", "/onboarding", "/dq")
    ):
        return "dh_gov_rsi_routes"
    if any(k in p for k in ("/connections", "/probes", "/configuration")):
        return "dh_connections"
    if "/snapshots" in p or "/evidence" in p or "/correction" in p:
        return "dh_snapshots"
    if "/warehouse" in p or "/local-store" in p:
        return "dh_warehouse"
    if "/bridge" in p:
        return "dh_bridge"
    return "dh_http_routes"


def _classify_generic_layer(rel_path: str) -> str:
    name = Path(rel_path).name.lower()
    if "route" in name or "api" in name or "view" in name:
        return "mod_routes"
    if any(
        k in name
        for k in (
            "store",
            "storage",
            "db",
            "sqlite",
            "bridge",
            "adapter",
            "client",
            "reader",
            "repo",
        )
    ):
        return "mod_storage"
    if any(k in name for k in ("model", "schema", "contract", "type", "config", "policy", "spec")):
        return "mod_models"
    return "mod_service"


def _extract_top_symbols(tree: ast.AST, limit: int = 8) -> list[str]:
    symbols: list[str] = []
    for node in getattr(tree, "body", ()):
        if isinstance(
            node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ) and not node.name.startswith("_"):
            symbols.append(node.name)
            if len(symbols) >= limit:
                break
    return symbols


def _get_module_static_internals(
    node_id: str,
    base_domain_files: list[dict[str, Any]],
    max_mtime_ns: int,
) -> dict[str, Any]:
    """Return 30s TTL-cached static file grouping, AST edges, and top symbols for one module."""
    now = time.monotonic()
    cache_key = (str(_PACKAGE_ROOT), node_id, int(max_mtime_ns))
    with _MODULE_STATIC_CACHE_LOCK:
        cached = _MODULE_STATIC_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < _MODULE_STATIC_TTL_SEC:
            return cached[1]

    if node_id == "datahub":
        dh_root = _PACKAGE_ROOT / "datahub"
        files_by_sub: dict[str, list[dict[str, Any]]] = defaultdict(list)
        file_to_sub: dict[str, str] = {}
        ast_internal_edges: Counter[tuple[str, str]] = Counter()
        symbols_by_sub: dict[str, list[str]] = defaultdict(list)
        total_lines = 0

        for fitem in base_domain_files:
            rel_full = fitem["path"].removeprefix("app/research_web/")
            rel_under_dh = rel_full.removeprefix("datahub/")
            sub_id = _classify_datahub_subnode(rel_under_dh)
            files_by_sub[sub_id].append(fitem)
            file_to_sub[rel_under_dh.removesuffix(".py")] = sub_id
            total_lines += int(fitem["lines"])

        for fitem in base_domain_files:
            rel_full = fitem["path"].removeprefix("app/research_web/")
            if not rel_full.startswith("datahub/"):
                continue
            rel_under_dh = rel_full.removeprefix("datahub/")
            src_sub = _classify_datahub_subnode(rel_under_dh)
            abs_p = dh_root / rel_under_dh
            try:
                text = abs_p.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(text, filename=rel_under_dh)
            except (OSError, SyntaxError):
                continue
            if len(symbols_by_sub[src_sub]) < 8:
                for sym in _extract_top_symbols(tree, limit=4):
                    if sym not in symbols_by_sub[src_sub]:
                        symbols_by_sub[src_sub].append(sym)
            seen_dsts: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level >= 1:
                    mod = node.module or ""
                    candidates = [mod.replace(".", "/")] if mod else [a.name for a in node.names]
                    for cand in candidates:
                        if not cand:
                            continue
                        dst_sub = file_to_sub.get(cand) or _classify_datahub_subnode(cand + ".py")
                        if dst_sub != src_sub:
                            seen_dsts.add(dst_sub)
            for dst_sub in seen_dsts:
                ast_internal_edges[(src_sub, dst_sub)] += 1

        computed: dict[str, Any] = {
            "domain_files": list(base_domain_files),
            "total_lines": total_lines,
            "files_by_sub": dict(files_by_sub),
            "file_to_sub": file_to_sub,
            "ast_internal_edges": ast_internal_edges,
            "symbols_by_sub": dict(symbols_by_sub),
        }
    elif node_id in _MODULE_INTERNAL_SPECS:
        mod_spec = _MODULE_INTERNAL_SPECS[node_id]
        domain_files = _collect_extra_domain_files(base_domain_files, mod_spec.extra_py_prefixes)
        total_lines = sum(int(f["lines"]) for f in domain_files)

        files_by_sub = defaultdict(list)
        file_to_sub = {}
        for fitem in domain_files:
            rel = fitem["path"].removeprefix("app/research_web/")
            sub_id = _classify_module_subnode(rel, mod_spec)
            files_by_sub[sub_id].append(fitem)
            file_to_sub[rel.removesuffix(".py")] = sub_id

        ast_internal_edges, symbols_by_sub = _scan_internal_ast_imports(domain_files, file_to_sub)
        computed = {
            "domain_files": domain_files,
            "total_lines": total_lines,
            "files_by_sub": dict(files_by_sub),
            "file_to_sub": file_to_sub,
            "ast_internal_edges": ast_internal_edges,
            "symbols_by_sub": dict(symbols_by_sub),
        }
    else:
        total_lines = sum(int(f["lines"]) for f in base_domain_files)
        files_by_layer: dict[str, list[dict[str, Any]]] = defaultdict(list)
        file_to_layer: dict[str, str] = {}
        for fitem in base_domain_files:
            rel = fitem["path"].removeprefix("app/research_web/")
            layer_id = _classify_generic_layer(rel)
            files_by_layer[layer_id].append(fitem)
            file_to_layer[rel.removesuffix(".py")] = layer_id

        ast_internal_edges, symbols_by_layer = _scan_internal_ast_imports(
            base_domain_files, file_to_layer
        )
        computed = {
            "domain_files": list(base_domain_files),
            "total_lines": total_lines,
            "files_by_sub": dict(files_by_layer),
            "file_to_sub": file_to_layer,
            "ast_internal_edges": ast_internal_edges,
            "symbols_by_sub": dict(symbols_by_layer),
        }

    with _MODULE_STATIC_CACHE_LOCK:
        # Evict stale entries for this node_id if mtime changed
        stale_keys = [
            k
            for k in _MODULE_STATIC_CACHE
            if k[0] == cache_key[0] and k[1] == node_id and k != cache_key
        ]
        for sk in stale_keys:
            _MODULE_STATIC_CACHE.pop(sk, None)
        _MODULE_STATIC_CACHE[cache_key] = (time.monotonic(), computed)
    return computed


def build_module_internal_topology(app: Any, node_id: str) -> dict[str, Any]:
    """Introspect internal sub-layers, real source files, symbols, and AST edges of one module."""
    started = time.perf_counter()
    spec = _SPEC_BY_ID.get(node_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"未找到架构模块：{node_id}")

    static_info = _scan_static_codebase()
    base_domain_files: list[dict[str, Any]] = list(static_info["files_by_domain"].get(node_id, []))
    mod_static = _get_module_static_internals(
        node_id, base_domain_files, int(static_info.get("max_mtime_ns") or 0)
    )
    domain_files: list[dict[str, Any]] = mod_static["domain_files"]
    total_lines: int = mod_static["total_lines"]
    files_by_sub: dict[str, list[dict[str, Any]]] = mod_static["files_by_sub"]
    file_to_sub: dict[str, str] = mod_static["file_to_sub"]
    ast_internal_edges: Counter[tuple[str, str]] = mod_static["ast_internal_edges"]
    symbols_by_sub: dict[str, list[str]] = mod_static["symbols_by_sub"]

    live_info = _collect_live_runtime(app)

    # Collect real routes belonging to this module
    module_routes: list[dict[str, Any]] = []
    for path, route in _iter_api_routes(getattr(app, "routes", ())):
        if not path.startswith(("/api/", "/mcp")):
            continue
        endpoint_mod = str(getattr(route.endpoint, "__module__", "") or "")
        if _match_route_domain(path, endpoint_mod) == node_id:
            methods = sorted(m for m in (route.methods or set()) if m not in {"HEAD", "OPTIONS"})
            module_routes.append(
                {
                    "path": path,
                    "methods": methods,
                    "module": endpoint_mod,
                    "name": str(route.name or ""),
                }
            )

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    stages: tuple[_StageSpec, ...]

    if node_id == "datahub":
        stages = _DATAHUB_INTERNAL_STAGES

        # Enrich D1 provider subnodes with real live source counts from admission_catalog()
        prov_counts: dict[str, dict[str, int]] = defaultdict(
            lambda: {"total": 0, "callable": 0, "failing": 0}
        )
        try:
            dh_obj = getattr(
                getattr(getattr(app, "state", None), "research", None), "datahub", None
            )
            cat = (
                dh_obj.admission_catalog()
                if dh_obj is not None and hasattr(dh_obj, "admission_catalog")
                else None
            )
            if isinstance(cat, dict) and isinstance(cat.get("sources"), list):
                for src in cat["sources"]:
                    if not isinstance(src, dict):
                        continue
                    sid = str(src.get("id") or "").lower()
                    if any(
                        k in sid
                        for k in ("wind", "tinysoft", "cjpy", "ifind", "gsdatabase", "alphadesk")
                    ):
                        bucket = "dh_prov_commercial"
                    elif any(k in sid for k in ("gj", "mysql", "quant")):
                        bucket = "dh_prov_gj_mysql"
                    elif any(
                        k in sid
                        for k in (
                            "mcp",
                            "fed",
                            "news",
                            "cls",
                            "cnstock",
                            "intel",
                            "rss",
                            "wgc",
                            "kapsarc",
                            "bea",
                        )
                    ):
                        bucket = "dh_prov_mcp_intel"
                    else:
                        bucket = "dh_prov_public"
                    prov_counts[bucket]["total"] += 1
                    rd = src.get("readiness") if isinstance(src.get("readiness"), dict) else {}
                    if rd.get("callable"):
                        prov_counts[bucket]["callable"] += 1
                    if (
                        rd.get("configured")
                        and rd.get("allowed")
                        and (
                            rd.get("failure_code")
                            or rd.get("health") in {"error", "unhealthy", "failed"}
                        )
                    ):
                        prov_counts[bucket]["failing"] += 1
        except Exception as exc:  # noqa: BLE001
            log.debug(
                "architecture_topology_datahub_internal_probe_skipped",
                error_type=type(exc).__name__,
            )

        dh_active = "datahub" in live_info["active_nodes"]
        dh_counters = live_info["summary_counters"]
        dh_brief = live_info.get("brief_data") or {}
        for (
            sub_id,
            stage_id,
            title,
            short_title,
            icon,
            auto_mode,
            summary,
            _tokens,
        ) in _DATAHUB_SUB_SPECS:
            sfiles = files_by_sub.get(sub_id, [])
            sroutes = [
                r
                for r in module_routes
                if _classify_datahub_route(r["path"], r["module"]) == sub_id
            ]
            metrics: list[dict[str, str]] = []
            status = "ready"
            if sub_id in prov_counts and prov_counts[sub_id]["total"] > 0:
                pc = prov_counts[sub_id]
                metrics.append(
                    {
                        "label": "可用源",
                        "value": f"{pc['callable']}/{pc['total']}",
                        "tone": "success" if pc["failing"] == 0 else "warning",
                    }
                )
                if pc["failing"] > 0:
                    metrics.append({"label": "异常", "value": str(pc["failing"]), "tone": "danger"})
                    status = "warning"
                elif dh_active:
                    status = "active"
            elif sub_id == "dh_core" and dh_counters["data_sources_total"] > 0:
                metrics.append(
                    {
                        "label": "可用源",
                        "value": f"{dh_counters['data_sources_callable']}/{dh_counters['data_sources_total']}",
                        "tone": (
                            "success" if dh_counters["data_sources_failing"] == 0 else "warning"
                        ),
                    }
                )
                if dh_counters["data_sources_failing"] > 0:
                    metrics.append(
                        {
                            "label": "异常源",
                            "value": str(dh_counters["data_sources_failing"]),
                            "tone": "danger",
                        }
                    )
                status = (
                    "active"
                    if dh_active
                    else ("warning" if dh_counters["data_sources_failing"] > 0 else "ready")
                )
            elif sub_id in {"dh_broker_engine", "dh_http_routes"} and dh_active:
                status = "active"
                metrics = [
                    {"label": "实时态", "value": "运行中", "tone": "success"},
                    {"label": "文件", "value": str(len(sfiles)), "tone": "neutral"},
                ]
            elif sub_id == "dh_gov_rsi_routes" and (
                dh_counters["rsi_pending_proposals"] > 0 or dh_brief.get("rsi_probed")
            ):
                if dh_counters["rsi_pending_proposals"] > 0:
                    status = "warning"
                    metrics.append(
                        {
                            "label": "待审提案",
                            "value": str(dh_counters["rsi_pending_proposals"]),
                            "tone": "warning",
                        }
                    )
                if dh_brief.get("rsi_probed"):
                    fr = float(dh_brief.get("rsi_friction_rate") or 0.0)
                    metrics.append(
                        {
                            "label": "摩擦率",
                            "value": f"{fr * 100:.1f}%",
                            "tone": "warning" if fr >= 0.1 else "success",
                        }
                    )
            else:
                metrics = [
                    {"label": "文件", "value": str(len(sfiles)), "tone": "neutral"},
                    {
                        "label": "代码",
                        "value": f"{sum(int(f['lines']) for f in sfiles)} 行",
                        "tone": "neutral",
                    },
                ]
            nodes.append(
                {
                    "id": sub_id,
                    "stage": stage_id,
                    "title": title,
                    "short_title": short_title,
                    "icon": icon,
                    "href": spec.href,
                    "summary": summary,
                    "automation_mode": auto_mode,
                    "status": status,
                    "discovered": False,
                    "route_count": len(sroutes),
                    "routes": sroutes[:20],
                    "file_count": len(sfiles),
                    "line_count": sum(int(f["lines"]) for f in sfiles),
                    "backend_files": sfiles[:20],
                    "frontend_files": symbols_by_sub.get(sub_id, [])[:8],
                    "storage_targets": (
                        [f"核心符号: {', '.join(symbols_by_sub.get(sub_id, [])[:4])}"]
                        if symbols_by_sub.get(sub_id)
                        else []
                    ),
                    "metrics": metrics[:2],
                }
            )

        # Canonical internal DataHub dataflow + live AST verification
        dh_canonical: tuple[tuple[str, str, str, str], ...] = (
            ("dh_prov_commercial", "dh_snapshots", "dataflow", "商业源响应冻结入快照"),
            ("dh_prov_gj_mysql", "dh_warehouse", "dataflow", "国金/MySQL 结构化行情与财务"),
            ("dh_prov_public", "dh_snapshots", "dataflow", "公开源行情与公告入快照"),
            ("dh_prov_mcp_intel", "dh_broker_engine", "dataflow", "金融 MCP 与资讯流聚合"),
            ("dh_prov_commercial", "dh_bridge", "dataflow", "非主租户本机代理执行"),
            ("dh_snapshots", "dh_broker_engine", "dataflow", "不可变快照与缓存命中"),
            ("dh_warehouse", "dh_core", "dataflow", "WorkDisk PIT 湖毫秒读穿"),
            ("dh_bridge", "dh_broker_engine", "dataflow", "远程回传冻结快照"),
            ("dh_connections", "dh_broker_engine", "dataflow", "凭据准入与健康探针权重"),
            ("dh_broker_engine", "dh_core", "dataflow", "选路互证结果汇入总控"),
            ("dh_core", "dh_http_routes", "dataflow", "响应 HTTP / 执行端点"),
            ("dh_contracts", "dh_http_routes", "dataflow", "四通道 Schema 校验"),
            ("dh_contracts", "dh_gov_rsi_routes", "dataflow", "合约摩擦检测与治理规则"),
            (
                "dh_gov_rsi_routes",
                "dh_broker_engine",
                "rsi_feedback",
                "验证通过的 RSI 路由/别名覆盖回写",
            ),
        )
        canonical_pairs = {(s, d) for s, d, _, _ in dh_canonical}
        for src, dst, kind, label in dh_canonical:
            w = ast_internal_edges.get((src, dst), 0) + ast_internal_edges.get((dst, src), 0)
            edges.append(
                {
                    "id": f"{src}__{dst}__{kind}",
                    "source": src,
                    "target": dst,
                    "kind": kind,
                    "channel": _classify_edge_channel(src, dst, kind),
                    "label": label,
                    "ast_imports": w,
                    "verified_by_ast": w > 0,
                    "active": False,
                }
            )
        for (src, dst), w in sorted(ast_internal_edges.items(), key=lambda kv: (-kv[1], kv[0])):
            if (src, dst) in canonical_pairs or (dst, src) in canonical_pairs:
                continue
            edges.append(
                {
                    "id": f"{src}__{dst}__code_import",
                    "source": src,
                    "target": dst,
                    "kind": "code_import",
                    "channel": _classify_edge_channel(src, dst, "code_import"),
                    "label": f"内部导入 ({w} 处)",
                    "ast_imports": w,
                    "verified_by_ast": True,
                    "active": False,
                }
            )
            if len(edges) >= 36:
                break
    elif node_id in _MODULE_INTERNAL_SPECS:
        mod_spec = _MODULE_INTERNAL_SPECS[node_id]

        routes_by_sub: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for route_item in module_routes:
            target_sub = _classify_module_route(route_item, mod_spec, file_to_sub)
            routes_by_sub[target_sub].append(route_item)

        parent_active = node_id in live_info["active_nodes"]
        parent_hint = live_info["node_status_hints"].get(node_id)
        mod_counters = live_info["summary_counters"]
        mod_brief = live_info.get("brief_data") or {}
        bus_hits_for_node = sum(
            1 for ev in get_flow_event_bus(app).recent(limit=24) if ev.get("node_id") == node_id
        )
        populated_sub_ids: set[str] = set()
        populated_stage_ids: set[str] = set()

        for sub in mod_spec.subnodes:
            sfiles = files_by_sub.get(sub.id, [])
            sroutes = routes_by_sub.get(sub.id, [])
            if not sfiles and not sroutes:
                continue
            sub_lines = sum(int(f["lines"]) for f in sfiles)
            syms = symbols_by_sub.get(sub.id, [])
            status = "ready"
            if parent_active and sub.stage == mod_spec.stages[0].id:
                status = "active"
            elif parent_hint in {"warning", "blocked"} and sub.automation_mode == "manual_gate":
                status = parent_hint

            if sroutes:
                metrics = [
                    {"label": "路由", "value": str(len(sroutes)), "tone": "info"},
                    {"label": "代码", "value": f"{sub_lines} 行", "tone": "neutral"},
                ]
            else:
                metrics = [
                    {"label": "文件", "value": str(len(sfiles)), "tone": "neutral"},
                    {"label": "代码", "value": f"{sub_lines} 行", "tone": "neutral"},
                ]

            # Living internal cutaway telemetry per major module
            live_override: list[dict[str, str]] = []
            if node_id == "reports":
                if sub.id in {"rp_routes", "rp_orchestration"}:
                    if mod_counters["workflows_running"] > 0:
                        status = "active"
                        live_override.append(
                            {
                                "label": "生成中",
                                "value": str(mod_counters["workflows_running"]),
                                "tone": "success",
                            }
                        )
                    elif mod_counters["workflows_total"] > 0:
                        live_override.append(
                            {
                                "label": "工作流",
                                "value": str(mod_counters["workflows_total"]),
                                "tone": "neutral",
                            }
                        )
                elif sub.id in {"rp_draft_quality", "rp_templates_ooxml"}:
                    if mod_counters["workflows_blocked"] > 0:
                        status = "blocked"
                        live_override.append(
                            {
                                "label": "数据阻塞",
                                "value": str(mod_counters["workflows_blocked"]),
                                "tone": "danger",
                            }
                        )
                    if mod_counters["workflows_awaiting_review"] > 0:
                        if status != "blocked":
                            status = "warning"
                        live_override.append(
                            {
                                "label": "待审阅",
                                "value": str(mod_counters["workflows_awaiting_review"]),
                                "tone": "warning",
                            }
                        )
            elif node_id == "fingpt" and sub.id in {"fg_routes", "fg_orchestrator_core"}:
                if mod_counters["sessions_running"] > 0:
                    status = "active"
                    live_override.append(
                        {
                            "label": "活跃会话",
                            "value": str(mod_counters["sessions_running"]),
                            "tone": "success",
                        }
                    )
                elif mod_counters["sessions_total"] > 0:
                    live_override.append(
                        {
                            "label": "累计会话",
                            "value": str(mod_counters["sessions_total"]),
                            "tone": "neutral",
                        }
                    )
            elif node_id == "dq_governance" and sub.id in {"dq_quality_engine", "dq_gov_routes"}:
                core_f = int(mod_counters.get("data_sources_core_failing") or 0)
                opt_d = int(mod_counters.get("data_sources_optional_degraded") or 0)
                if core_f > 0:
                    status = "warning"
                    live_override.append(
                        {"label": "核心异常", "value": str(core_f), "tone": "danger"}
                    )
                if mod_counters["data_sources_total"] > 0:
                    live_override.append(
                        {
                            "label": "在线",
                            "value": f"{mod_counters['data_sources_callable']}/{mod_counters['data_sources_total']}",
                            "tone": "success" if core_f == 0 else "warning",
                        }
                    )
                    if core_f == 0 and opt_d > 0:
                        live_override.append(
                            {"label": "可选待配", "value": str(opt_d), "tone": "neutral"}
                        )
            elif node_id == "rsi_datahub" and sub.id in {"rd_service", "rd_routes", "rd_diagnoser"}:
                if mod_counters["rsi_pending_proposals"] > 0:
                    status = "warning"
                    live_override.append(
                        {
                            "label": "待审提案",
                            "value": str(mod_counters["rsi_pending_proposals"]),
                            "tone": "warning",
                        }
                    )
                if mod_brief.get("rsi_probed"):
                    fr = float(mod_brief.get("rsi_friction_rate") or 0.0)
                    if fr >= 0.1 and status == "ready":
                        status = "warning"
                    live_override.append(
                        {
                            "label": "摩擦率",
                            "value": f"{fr * 100:.1f}%",
                            "tone": "warning" if fr >= 0.1 else "success",
                        }
                    )
            elif node_id == "logic_os" and sub.id in {
                "lo_service_adj",
                "lo_radar_attr",
                "lo_routes",
            }:
                if bus_hits_for_node > 0:
                    status = "active"
                    live_override.append(
                        {"label": "近期触发", "value": str(bus_hits_for_node), "tone": "success"}
                    )
                elif parent_active:
                    status = "active"
                    live_override.append({"label": "运行态", "value": "活跃", "tone": "success"})
            elif node_id == "rsi_research" and sub.id in {
                "rr_routes_ctrl",
                "rr_service_repro",
                "rr_review_improve_core",
            }:
                if bus_hits_for_node > 0:
                    status = "active"
                    live_override.append(
                        {"label": "近期触发", "value": str(bus_hits_for_node), "tone": "success"}
                    )
                elif mod_counters["rsi_pending_proposals"] > 0 and sub.id == "rr_routes_ctrl":
                    live_override.append(
                        {
                            "label": "关联提案",
                            "value": str(mod_counters["rsi_pending_proposals"]),
                            "tone": "warning",
                        }
                    )
            elif node_id == "automation_gate" and sub.id in {"ag_execution", "ag_service"}:
                if mod_counters["automation_events_failed"] > 0:
                    status = "warning"
                    live_override.append(
                        {
                            "label": "失败/阻塞",
                            "value": str(mod_counters["automation_events_failed"]),
                            "tone": "danger",
                        }
                    )
                elif mod_counters["automation_events_total"] > 0:
                    live_override.append(
                        {
                            "label": "事件队列",
                            "value": str(mod_counters["automation_events_total"]),
                            "tone": "neutral",
                        }
                    )
            elif parent_active and (
                (node_id == "market" and sub.id == "mk_overview")
                or (node_id == "assets" and sub.id == "as_workspace_core")
                or (node_id == "local_store" and sub.id == "ls_sync_engine")
            ):
                status = "active"
                live_override.append(
                    {
                        "label": "运行态",
                        "value": "同步中" if node_id == "local_store" else "刷新中",
                        "tone": "success",
                    }
                )

            if live_override:
                metrics = (live_override + metrics)[:2]
            nodes.append(
                {
                    "id": sub.id,
                    "stage": sub.stage,
                    "title": sub.title,
                    "short_title": sub.short_title,
                    "icon": sub.icon,
                    "href": spec.href,
                    "summary": sub.summary,
                    "automation_mode": sub.automation_mode,
                    "status": status,
                    "discovered": False,
                    "route_count": len(sroutes),
                    "routes": sroutes[:20],
                    "file_count": len(sfiles),
                    "line_count": sub_lines,
                    "backend_files": sfiles[:20],
                    "frontend_files": syms[:8],
                    "storage_targets": [f"核心符号: {', '.join(syms[:4])}"] if syms else [],
                    "metrics": metrics[:2],
                }
            )
            populated_sub_ids.add(sub.id)
            populated_stage_ids.add(sub.stage)

        stages = tuple(s for s in mod_spec.stages if s.id in populated_stage_ids) or mod_spec.stages

        canonical_pairs: set[tuple[str, str]] = set()
        for src, dst, kind, label in mod_spec.canonical_edges:
            if src not in populated_sub_ids or dst not in populated_sub_ids:
                continue
            w = ast_internal_edges.get((src, dst), 0) + ast_internal_edges.get((dst, src), 0)
            edges.append(
                {
                    "id": f"{src}__{dst}__{kind}",
                    "source": src,
                    "target": dst,
                    "kind": kind,
                    "channel": _classify_edge_channel(src, dst, kind),
                    "label": label,
                    "ast_imports": w,
                    "verified_by_ast": w > 0,
                    "active": parent_active,
                }
            )
            canonical_pairs.add((src, dst))

        for (src, dst), w in sorted(ast_internal_edges.items(), key=lambda kv: (-kv[1], kv[0])):
            if src not in populated_sub_ids or dst not in populated_sub_ids:
                continue
            if (src, dst) in canonical_pairs or (dst, src) in canonical_pairs:
                continue
            edges.append(
                {
                    "id": f"{src}__{dst}__code_import",
                    "source": src,
                    "target": dst,
                    "kind": "code_import",
                    "channel": _classify_edge_channel(src, dst, "code_import"),
                    "label": f"内部导入 ({w} 处)",
                    "ast_imports": w,
                    "verified_by_ast": True,
                    "active": False,
                }
            )
            if len(edges) >= 32:
                break
    else:
        # Clean Chinese functional 4-layer fallback for any future newly discovered module.
        fallback_groups: tuple[tuple[str, str, str, str, str, str], ...] = (
            (
                "mod_routes",
                "mod_routes",
                "HTTP 路由与接口入口",
                "路由入口",
                "send",
                "接收外部请求、校验参数并分发至内部编排服务。",
            ),
            (
                "mod_service",
                "mod_service",
                "核心业务与编排服务",
                "核心编排",
                "cpu",
                "承载模块主体业务流、调度与跨子模块协调逻辑。",
            ),
            (
                "mod_models",
                "mod_models",
                "领域模型与契约规则",
                "模型与规则",
                "code",
                "定义数据结构、校验契约、策略配置与计算规则。",
            ),
            (
                "mod_storage",
                "mod_storage",
                "存储、桥接与外部适配",
                "存储与适配",
                "database",
                "负责本地持久化读写、外部服务适配与跨模块桥接。",
            ),
        )
        populated_layers: list[str] = []

        for sub_id, stage_id, title, short_title, icon, summary in fallback_groups:
            sfiles = files_by_sub.get(sub_id, [])
            sroutes = module_routes if sub_id == "mod_routes" else []
            if not sfiles and not sroutes:
                continue
            sub_lines = sum(int(f["lines"]) for f in sfiles)
            syms = symbols_by_sub.get(sub_id, [])
            metrics = (
                [
                    {"label": "路由", "value": str(len(sroutes)), "tone": "info"},
                    {"label": "代码", "value": f"{sub_lines} 行", "tone": "neutral"},
                ]
                if sroutes
                else [
                    {"label": "文件", "value": str(len(sfiles)), "tone": "neutral"},
                    {"label": "代码", "value": f"{sub_lines} 行", "tone": "neutral"},
                ]
            )
            nodes.append(
                {
                    "id": sub_id,
                    "stage": stage_id,
                    "title": title,
                    "short_title": short_title,
                    "icon": icon,
                    "href": spec.href,
                    "summary": summary,
                    "automation_mode": spec.automation_mode,
                    "status": "ready",
                    "discovered": False,
                    "route_count": len(sroutes),
                    "routes": sroutes[:20],
                    "file_count": len(sfiles),
                    "line_count": sub_lines,
                    "backend_files": sfiles[:20],
                    "frontend_files": syms[:8],
                    "storage_targets": [f"核心符号: {', '.join(syms[:4])}"] if syms else [],
                    "metrics": metrics[:2],
                }
            )
            populated_layers.append(sub_id)

        populated_set = set(populated_layers)
        stages = (
            tuple(s for s in _GENERIC_INTERNAL_STAGES if s.id in populated_set)
            or _GENERIC_INTERNAL_STAGES
        )

        # Bottom-up canonical dataflow edges across populated functional layers.
        bottom_up = [
            lid
            for lid in ("mod_storage", "mod_models", "mod_service", "mod_routes")
            if lid in populated_set
        ]
        canonical_pairs: set[tuple[str, str]] = set()
        for idx in range(len(bottom_up) - 1):
            src, dst = bottom_up[idx], bottom_up[idx + 1]
            w = ast_internal_edges.get((src, dst), 0) + ast_internal_edges.get((dst, src), 0)
            edges.append(
                {
                    "id": f"{src}__{dst}__dataflow",
                    "source": src,
                    "target": dst,
                    "kind": "dataflow",
                    "channel": _classify_edge_channel(src, dst, "dataflow"),
                    "label": "内部层级数据流转",
                    "ast_imports": w,
                    "verified_by_ast": w > 0,
                    "active": False,
                }
            )
            canonical_pairs.add((src, dst))

        for (src, dst), w in sorted(ast_internal_edges.items(), key=lambda kv: (-kv[1], kv[0])):
            if (src, dst) in canonical_pairs or (dst, src) in canonical_pairs:
                continue
            edges.append(
                {
                    "id": f"{src}__{dst}__code_import",
                    "source": src,
                    "target": dst,
                    "kind": "code_import",
                    "channel": _classify_edge_channel(src, dst, "code_import"),
                    "label": f"内部导入 ({w} 处)",
                    "ast_imports": w,
                    "verified_by_ast": True,
                    "active": False,
                }
            )

    auto_n = sum(1 for n in nodes if n["automation_mode"] == "auto")
    hyb_n = sum(1 for n in nodes if n["automation_mode"] == "hybrid")
    man_n = sum(1 for n in nodes if n["automation_mode"] == "manual_gate")
    auto_pct = round(((auto_n + 0.5 * hyb_n) / max(len(nodes), 1)) * 100)
    fp = hashlib.sha256(
        "\n".join(f"{n['id']}:{n['file_count']}:{n['line_count']}" for n in nodes).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "schema": "rwb-architecture-topology-v1",
        "scope": "module",
        "parent_node": {
            "id": spec.id,
            "title": spec.title,
            "short_title": spec.short_title,
            "stage": spec.stage,
            "href": spec.href,
        },
        "generated_at": datetime.now(UTC).isoformat(),
        "git_head": _read_git_head(),
        "topology_hash": fp,
        "build_ms": round((time.perf_counter() - started) * 1000.0, 1),
        "summary": {
            "total_nodes": len(nodes),
            "discovered_nodes": 0,
            "total_routes": len(module_routes),
            "total_py_files": len(domain_files),
            "total_py_lines": total_lines,
            "total_edges": len(edges),
            "ast_verified_edges": sum(1 for e in edges if e["verified_by_ast"]),
            "rsi_feedback_edges": sum(1 for e in edges if e["kind"] == "rsi_feedback"),
            "automation_readiness_pct": auto_pct,
            "automation_breakdown": {"auto": auto_n, "hybrid": hyb_n, "manual_gate": man_n},
            "runtime": live_info["summary_counters"],
            "active_witness_flags": live_info["witness_flags"],
        },
        "stages": [
            {"id": s.id, "code": s.code, "title": s.title, "subtitle": s.subtitle, "order": s.order}
            for s in stages
        ],
        "nodes": nodes,
        "edges": edges,
        "recent_events": [
            e for e in get_flow_event_bus(app).recent(limit=16) if e.get("node_id") == node_id
        ],
    }


@router.get("/architecture-topology")
async def get_architecture_topology(request: Request) -> dict[str, Any]:
    """Return live code-introspected architecture topology and runtime state."""
    return build_architecture_topology(request.app)


@router.get("/architecture-topology/module/{node_id}")
async def get_module_internal_topology(request: Request, node_id: str) -> dict[str, Any]:
    """Return internal sub-layer architecture for a specific RWB module (e.g. datahub)."""
    return build_module_internal_topology(request.app, node_id)


@router.get("/architecture-topology/history")
async def get_architecture_topology_history(limit: int = 6) -> dict[str, Any]:
    """Return recent git commits mapped to touched RWB architecture modules."""
    return build_architecture_git_history(limit=limit)


@router.get("/architecture-topology/code-peek")
async def get_architecture_topology_code_peek(
    request: Request,
    path: str,
    node_id: str | None = None,
) -> dict[str, Any]:
    """Return sandboxed symbols, sanitized preview, and recent node logs for an RWB source file."""
    return build_architecture_code_peek(request.app, rel_path=path, node_id=node_id)


@router.get("/architecture-flow/recent")
async def get_architecture_flow_recent(request: Request) -> dict[str, Any]:
    """Return recent live HTTP operation pulses from the in-memory ring buffer."""
    bus = get_flow_event_bus(request.app)
    return {
        "schema": "rwb-architecture-flow-recent-v1",
        "items": bus.recent(limit=24),
    }


@router.get("/architecture-flow/stream")
async def stream_architecture_flow(request: Request) -> StreamingResponse:
    """Server-Sent Events stream emitting live cross-module operation pulses."""
    bus = get_flow_event_bus(request.app)

    async def event_generator():
        entry = bus.subscribe()
        _loop, queue = entry
        try:
            snapshot = json.dumps({"items": bus.recent(limit=16)}, ensure_ascii=False)
            yield f"event: snapshot\ndata: {snapshot}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    payload = json.dumps(event, ensure_ascii=False)
                    yield f"event: pulse\ndata: {payload}\n\n"
                except TimeoutError:
                    yield SSE_HEARTBEAT_FRAME
        except asyncio.CancelledError:
            return
        finally:
            bus.unsubscribe(entry)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
