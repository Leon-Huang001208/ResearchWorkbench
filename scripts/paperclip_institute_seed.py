#!/usr/bin/env python3
"""Idempotent seed for the Research Workbench Institute (RWB) on local Paperclip (127.0.0.1:8090).

Seeds:
- 1 Company: 投研研究所 (RWB) (issuePrefix="RWB")
- 15 Agents across a 3-layer hierarchy (L0 Chief -> L1 8 Chiefs -> L2 6 Industry Analysts)
- 4 Hierarchical OKR Goals (1 company root + 3 team goals)
- 4 Real Research Projects linked to lead agents and OKR goals
- 6 Real Research Issues grounded in verified Pilot A/B PIT evidence and 510300.SH F5 review
"""

from __future__ import annotations

import argparse
import importlib
import json
import logging
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "http://127.0.0.1:8090"
FORBIDDEN_PORTS = frozenset({8443, 8097})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})

COMPANY_NAME = "投研研究所 (RWB)"
COMPANY_MATCH_NAMES = frozenset({"投研研究所", "投研研究所 (RWB)"})
COMPANY_ISSUE_PREFIX = "RWB"
COMPANY_DESCRIPTION = (
    "Research Workbench 卖方建制×买方独立红队多 Agent 自进化投研体系"
    "（只读投研模式，严格隔离研发工作区）"
)

DEFAULT_WORKSPACE_DIR = Path.home() / ".research-workbench" / "paperclip-workspace"
PREFERRED_ADAPTERS = ("claude_local", "codex_local", "gemini_local", "cursor", "opencode_local")

log = logging.getLogger("scripts.paperclip_institute_seed")


class PaperclipSeedError(RuntimeError):
    """Fail-closed error raised during Paperclip Institute seeding."""


@dataclass(frozen=True, slots=True)
class AgentSpec:
    name: str
    role: str
    title: str
    icon: str
    capabilities: str
    manager_name: str | None


@dataclass(frozen=True, slots=True)
class GoalSpec:
    key: str
    title: str
    description: str
    level: str
    status: str
    parent_key: str | None
    owner_agent_name: str


@dataclass(frozen=True, slots=True)
class ProjectSpec:
    key: str
    name: str
    description: str
    status: str
    lead_agent_name: str
    goal_key: str
    icon: str
    color: str
    target_date: str


@dataclass(frozen=True, slots=True)
class IssueSpec:
    title: str
    description: str
    status: str
    priority: str
    project_key: str
    goal_key: str
    assignee_agent_name: str


AGENT_SPECS: tuple[AgentSpec, ...] = (
    # L0: Chief Coordinator
    AgentSpec(
        name="投委会总编",
        role="ceo",
        title="Chief Coordinator · 投委会总编",
        icon="crown",
        capabilities=(
            "Chief Coordinator · 统筹总量研究、六大产业组、买方独立红队与 Skill 进化官，"
            "主导多空分歧裁决与研究资源调度"
        ),
        manager_name=None,
    ),
    # L1: 8 Chiefs reporting to 投委会总编
    AgentSpec(
        name="宏观经济首席",
        role="researcher",
        title="总量研究 · 宏观经济首席",
        icon="globe",
        capabilities="总量研究 · 宏观周期、社融通胀、PMI 与美联储流动性",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="地缘政策首席",
        role="researcher",
        title="总量研究 · 地缘政策首席",
        icon="shield",
        capabilities="总量研究 · 政策窗口、关税地缘与监管节奏",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="策略与资金流首席",
        role="researcher",
        title="总量研究 · 策略与资金流首席",
        icon="radar",
        capabilities="总量研究 · 大类风格轮动、市场广度与国家队宽基 ETF 日频净申赎",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="固收与黄金大宗首席",
        role="cfo",
        title="总量研究 · 固收与黄金大宗首席",
        icon="gem",
        capabilities="总量研究 · 中美国债收益率曲线、实际利率锚与黄金防御配置",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="金工量化首席",
        role="cto",
        title="总量研究 · 金工量化首席",
        icon="cpu",
        capabilities="总量研究 · PIT 零前视因子挖掘、Polars 双重回测与 Pilot A/B 自进化实证",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="产业研究总监",
        role="pm",
        title="产业研究 · 产业研究总监",
        icon="telescope",
        capabilities="产业研究 · 统筹六大产业组申万 31 行业周期、景气度与个股排雷",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="买方独立红队首席",
        role="qa",
        title="独立制衡 · 买方独立红队首席",
        icon="swords",
        capabilities="独立制衡 · 专职反过拟合审计、前视偏差与锁仓 Vault 一票否决",
        manager_name="投委会总编",
    ),
    AgentSpec(
        name="Skill 与工具进化官",
        role="engineer",
        title="能力中枢 · Skill 与工具进化官",
        icon="sparkles",
        capabilities=("能力中枢 · 将复盘教训与红队失败案例沉淀为可复用投研 Skill 与 DataHub 工具"),
        manager_name="投委会总编",
    ),
    # L2: 6 Industry Analysts reporting to 产业研究总监
    AgentSpec(
        name="大科技研究员",
        role="researcher",
        title="产业组 · 大科技研究员",
        icon="circuit-board",
        capabilities="TMT / AI 算力 / 半导体端到端覆盖",
        manager_name="产业研究总监",
    ),
    AgentSpec(
        name="制造新能源研究员",
        role="researcher",
        title="产业组 · 制造新能源研究员",
        icon="zap",
        capabilities="高端制造 / 光伏锂电 / 汽车军工端到端覆盖",
        manager_name="产业研究总监",
    ),
    AgentSpec(
        name="大消费研究员",
        role="researcher",
        title="产业组 · 大消费研究员",
        icon="heart",
        capabilities="食品饮料 / 家电零售 / 农业社服端到端覆盖",
        manager_name="产业研究总监",
    ),
    AgentSpec(
        name="医药保健研究员",
        role="researcher",
        title="产业组 · 医药保健研究员",
        icon="microscope",
        capabilities="创新药 / 医疗器械 / CXO 端到端覆盖",
        manager_name="产业研究总监",
    ),
    AgentSpec(
        name="能源基建研究员",
        role="researcher",
        title="产业组 · 能源基建研究员",
        icon="flame",
        capabilities="煤炭石油 / 有色公用 / 交运基建端到端覆盖",
        manager_name="产业研究总监",
    ),
    AgentSpec(
        name="金融地产研究员",
        role="researcher",
        title="产业组 · 金融地产研究员",
        icon="database",
        capabilities="银行保险 / 非银券商 / 地产高股息端到端覆盖",
        manager_name="产业研究总监",
    ),
)

GOAL_SPECS: tuple[GoalSpec, ...] = (
    GoalSpec(
        key="goal_pit_alpha",
        title="建设零前视严格 PIT 自进化投研底座",
        description=(
            "全研究所所有策略与专题研究强制通过 T-1 截断、锁仓金库（Vault）盲考与红队反证审计，"
            "严守只读投研边界并隔离研发工作区。"
        ),
        level="company",
        status="active",
        parent_key=None,
        owner_agent_name="投委会总编",
    ),
    GoalSpec(
        key="goal_etf_timing",
        title="国家队宽基 ETF 资金流择时 V3 锁仓验证与投委会定案",
        description=(
            "完成 8 只宽基 ETF 日频份额（FEZS 折算清洗）非对称资金流择时模型在锁仓金库期的"
            "回撤控制与过拟合复验。"
        ),
        level="team",
        status="achieved",
        parent_key="goal_pit_alpha",
        owner_agent_name="策略与资金流首席",
    ),
    GoalSpec(
        key="goal_macro_defense",
        title="跨资产宏观利率、黄金实际利率锚与债金防御盾校准",
        description=(
            "打通 5Y/10Y 中美国债曲线、黄金现货（AU0/XAUUSD）与五态市场土壤 3 日滞回模型，"
            "校准红利股息利差与防御资产配置阈值。"
        ),
        level="team",
        status="active",
        parent_key="goal_pit_alpha",
        owner_agent_name="固收与黄金大宗首席",
    ),
    GoalSpec(
        key="goal_f5_coverage",
        title="六大产业组 F5 白盒结构扫描与历史拐点案例库沉淀",
        description=(
            "推动六大产业组常态化使用 0-Token F5 确定性 K 线标注与筹码套牢识别，"
            "并将正反复盘案例沉淀为可复用原子 Skill。"
        ),
        level="team",
        status="active",
        parent_key="goal_pit_alpha",
        owner_agent_name="产业研究总监",
    ),
)

PROJECT_SPECS: tuple[ProjectSpec, ...] = (
    ProjectSpec(
        key="prj_dividend_pit",
        name="中证红利 PIT 自进化专题",
        description=(
            "围绕中证红利 H00922 与 5Y/10Y 国债利差开展严格 T-1 零前视实证（Pilot A），"
            "跟踪高股息拥挤度、V2 过拟合淘汰教训与红利防御风格切换。"
        ),
        status="in_progress",
        lead_agent_name="金工量化首席",
        goal_key="goal_pit_alpha",
        icon="cpu",
        color="#2563eb",
        target_date="2027-03-31",
    ),
    ProjectSpec(
        key="prj_national_etf_flow",
        name="国家队宽基 ETF 资金流择时",
        description=(
            "跟踪 510300/510050/510500/159915 等 8 只宽基 ETF 日频净申赎与 FEZS 折算清洗，"
            "落地非对称防飞刀护盘识别与高位集中赎回降温预警（Pilot B）。"
        ),
        status="in_progress",
        lead_agent_name="策略与资金流首席",
        goal_key="goal_etf_timing",
        icon="radar",
        color="#059669",
        target_date="2027-02-28",
    ),
    ProjectSpec(
        key="prj_gold_macro_anchor",
        name="黄金宏观与中美实际利率锚",
        description=(
            "监测美债实际利率、央行购金、上金所 AU0 溢价与国内五态土壤变化，"
            "构建权益进攻与债金防御的跨资产校准基准。"
        ),
        status="in_progress",
        lead_agent_name="固收与黄金大宗首席",
        goal_key="goal_macro_defense",
        icon="gem",
        color="#d97706",
        target_date="2027-04-30",
    ),
    ProjectSpec(
        key="prj_chip_washout_radar",
        name="A 股筹码套牢与洗盘共振雷达",
        description=(
            "基于 WorkDisk 本地日线与 0-Token F5 确定性标注引擎，识别六大产业核心标的"
            "套牢区压力、缩量洗盘与右侧突破共振信号。"
        ),
        status="in_progress",
        lead_agent_name="产业研究总监",
        goal_key="goal_f5_coverage",
        icon="telescope",
        color="#7c3aed",
        target_date="2027-06-30",
    ),
)


def _configure_logging() -> None:
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    log.propagate = False
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(handler)


def _validate_base_url(base_url: str) -> str:
    parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
    if parsed.scheme not in {"http", "https"}:
        raise PaperclipSeedError(f"Unsupported URL scheme in base_url={base_url!r}")
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        raise PaperclipSeedError(f"Refusing non-loopback Paperclip target: {base_url!r}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port in FORBIDDEN_PORTS:
        raise PaperclipSeedError(f"Refusing forbidden Paperclip port {port} in {base_url!r}")
    return f"{parsed.scheme}://{host}:{port}"


class PaperclipClient:
    """Minimal stdlib JSON HTTP client for local Paperclip API."""

    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self.base_url = _validate_base_url(base_url)
        self.timeout = timeout

    def request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        data: bytes | None = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise PaperclipSeedError(
                f"HTTP {exc.code} {method} {path} failed: {body[:600]}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise PaperclipSeedError(f"Request {method} {path} failed: {exc}") from exc

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def post(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request("POST", path, payload)

    def patch(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request("PATCH", path, payload)


def _load_real_pilot_summaries() -> dict[str, dict[str, Any]]:
    """Optionally load live Pilot A/B metrics from WorkDisk without failing when absent."""
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    try:
        mod = importlib.import_module("app.research_web.rsi_institute.service")
        get_pilots = getattr(mod, "_get_cached_pilots", None)
        summarize = getattr(mod, "_summarize_pilot", None)
        if not callable(get_pilots) or not callable(summarize):
            return {}
        raw_map = get_pilots()
        if not isinstance(raw_map, dict):
            return {}
        out: dict[str, dict[str, Any]] = {}
        for pilot_id, raw in raw_map.items():
            if isinstance(raw, dict):
                out[str(pilot_id)] = summarize(raw)
        return out
    except Exception as exc:  # noqa: BLE001 - optional enrichment when running under system python
        log.info("pilot_live_probe_skipped reason=%s", exc)
        return {}


def _build_issue_specs(pilots: dict[str, dict[str, Any]]) -> tuple[IssueSpec, ...]:
    pilot_b = pilots.get("pilot_b_national_etf")
    pilot_a = pilots.get("pilot_a_dividend")

    if pilot_b:
        pilot_b_desc = (
            f"数据源：{pilot_b.get('data_source')}（{pilot_b.get('date_range')}，"
            f"{pilot_b.get('rows_used')} 行，PIT 滞后 T-{pilot_b.get('pit_lag_days', 1)}，"
            f"Vault 锁仓={pilot_b.get('vault_locked')}）。\n"
            f"实证结论：{pilot_b.get('headline')}\n"
            f"关键指标：V3 锁仓年化 {pilot_b.get('best_vault_ann_pct'):+.2f}% vs V1 "
            f"{pilot_b.get('v1_vault_ann_pct'):+.2f}%（BH {pilot_b.get('bh_vault_ann_pct'):+.2f}%）；"
            f"最大回撤 {pilot_b.get('best_vault_dd_pct'):.2f}% vs BH "
            f"{pilot_b.get('bh_vault_dd_pct'):.2f}%（改善 {pilot_b.get('dd_improve_vs_bh_pp'):+.2f}pp），"
            f"锁仓胜率 {pilot_b.get('best_vault_win_rate_pct'):.2f}%。"
        )
    else:
        pilot_b_desc = (
            "数据源：WorkDisk 实盘日频湖 etf_shares_pit.parquet + market_regime_daily.parquet"
            "（2018-01-02..2026-12-31，2184 行，strict T-1 PIT，Vault 锁仓）。\n"
            "实证结论：V3 晋级候选——锁仓年化 +1.37% vs V1 -0.60%（BH +2.95%），"
            "最大回撤 -16.08% vs BH -21.93%（改善 +5.85pp），胜率 54.08%；"
            "V2 在验证期领先但锁仓年过拟合淘汰。"
        )

    if pilot_a:
        pilot_a_desc = (
            f"数据源：{pilot_a.get('data_source')}（{pilot_a.get('date_range')}，"
            f"{pilot_a.get('rows_used')} 行，PIT 滞后 T-{pilot_a.get('pit_lag_days', 1)}，"
            f"Vault 锁仓={pilot_a.get('vault_locked')}）。\n"
            f"实证结论：{pilot_a.get('headline')}\n"
            f"关键指标：V3 锁仓年化 {pilot_a.get('best_vault_ann_pct'):+.2f}% vs V1 "
            f"{pilot_a.get('v1_vault_ann_pct'):+.2f}%（跑输 BH "
            f"{pilot_a.get('bh_vault_ann_pct'):+.2f}%）；最大回撤 "
            f"{pilot_a.get('best_vault_dd_pct'):.2f}% vs BH "
            f"{pilot_a.get('bh_vault_dd_pct'):.2f}%，胜率 "
            f"{pilot_a.get('best_vault_win_rate_pct'):.2f}%。严守反过拟合纪律暂留观察池。"
        )
    else:
        pilot_a_desc = (
            "数据源：WorkDisk Real PIT csi_dividend_daily.csv + rates_daily.csv"
            "（2014-01-02..2026-12-22，3154 行，strict T-1 PIT，Vault 锁仓）。\n"
            "实证结论：暂入观察池（未晋级）——V3 锁仓年化 -2.02% 略胜 V1 -2.39%，"
            "但跑输买入持有 BH +4.89%（回撤 -14.92% vs BH -14.44%，胜率 51.50%），"
            "严守反过拟合纪律不予包装晋级。"
        )

    return (
        IssueSpec(
            title="试点 B · 国家队宽基 ETF 净申赎 V3 锁仓金库实证",
            description=pilot_b_desc,
            status="done",
            priority="high",
            project_key="prj_national_etf_flow",
            goal_key="goal_etf_timing",
            assignee_agent_name="策略与资金流首席",
        ),
        IssueSpec(
            title="试点 A · 中证红利 H00922 动量+利率利差严格 PIT 复验",
            description=pilot_a_desc,
            status="done",
            priority="high",
            project_key="prj_dividend_pit",
            goal_key="goal_pit_alpha",
            assignee_agent_name="金工量化首席",
        ),
        IssueSpec(
            title="510300.SH 沪深 300 ETF F5 确定性结构与筹码洗盘复核",
            description=(
                "使用 0-Token F5 确定性 K 线标注引擎复核沪深 300 ETF（510300.SH）前高套牢密集成交区、"
                "缩量回踩支撑位与右侧量价共振信号，并与国家队宽基 ETF 日频净申赎数据交叉校验，"
                "形成可追溯白盒复核底稿。"
            ),
            status="backlog",
            priority="high",
            project_key="prj_chip_washout_radar",
            goal_key="goal_f5_coverage",
            assignee_agent_name="产业研究总监",
        ),
        IssueSpec(
            title="红队反证审计：复核试点 B V3 锁仓回撤改善与 V2 过拟合淘汰证据",
            description=(
                "按买方独立制衡纪律对 Pilot B V3 锁仓金库期换手、暴露度与回撤改善（+5.85pp）"
                "以及 Pilot A V2 过拟合淘汰链路执行独立反证审计，确认无前视偏差与事后调参包装。"
            ),
            status="backlog",
            priority="high",
            project_key="prj_national_etf_flow",
            goal_key="goal_etf_timing",
            assignee_agent_name="买方独立红队首席",
        ),
        IssueSpec(
            title="固收与黄金专题：中美国债利差、实际利率锚与防御盾配置校准",
            description=(
                "基于 WorkDisk 真实 5Y/10Y 中美国债收益率曲线与上金所 AU0 黄金数据，"
                "校核红利股息利差阈值、实际利率锚偏移与债金防御盾动态权重。"
            ),
            status="backlog",
            priority="medium",
            project_key="prj_gold_macro_anchor",
            goal_key="goal_macro_defense",
            assignee_agent_name="固收与黄金大宗首席",
        ),
        IssueSpec(
            title="沉淀 Pilot A/B 滞回过滤与反过拟合教训并升级研究所投研 Skill",
            description=(
                "将 Pilot A 锁仓期跑输买入持有诚实留观察池、Pilot B V2 过拟合淘汰与非对称防飞刀滞回"
                "沉淀为可复用投研 Skill 检查清单与 DataHub PIT 门禁规则。"
            ),
            status="backlog",
            priority="medium",
            project_key="prj_dividend_pit",
            goal_key="goal_pit_alpha",
            assignee_agent_name="Skill 与工具进化官",
        ),
    )


def _select_adapter(client: PaperclipClient) -> tuple[str, dict[str, Any]]:
    adapters = client.get("/api/adapters")
    if not isinstance(adapters, list):
        raise PaperclipSeedError("GET /api/adapters did not return a list")
    available: dict[str, dict[str, Any]] = {}
    for entry in adapters:
        if not isinstance(entry, dict):
            continue
        adapter_type = entry.get("type")
        if (
            isinstance(adapter_type, str)
            and entry.get("loaded") is True
            and entry.get("disabled") is not True
        ):
            available[adapter_type] = entry

    chosen: str | None = None
    for candidate in PREFERRED_ADAPTERS:
        if candidate in available:
            chosen = candidate
            break
    if chosen is None:
        for candidate in sorted(available):
            if candidate.endswith("_local"):
                chosen = candidate
                break
    if chosen is None:
        raise PaperclipSeedError(
            f"No active local adapter found in /api/adapters: {list(available)}"
        )

    DEFAULT_WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    adapter_config: dict[str, Any] = {"cwd": str(DEFAULT_WORKSPACE_DIR)}
    return chosen, adapter_config


def _ensure_company(client: PaperclipClient) -> tuple[dict[str, Any], bool]:
    companies = client.get("/api/companies")
    if not isinstance(companies, list):
        raise PaperclipSeedError("GET /api/companies did not return a list")
    for comp in companies:
        if not isinstance(comp, dict):
            continue
        if (
            comp.get("issuePrefix") == COMPANY_ISSUE_PREFIX
            or comp.get("name") in COMPANY_MATCH_NAMES
        ):
            log.info(
                "reusing_company id=%s name=%s prefix=%s",
                comp.get("id"),
                comp.get("name"),
                comp.get("issuePrefix"),
            )
            return comp, False

    created = client.post(
        "/api/companies",
        {
            "name": COMPANY_NAME,
            "description": COMPANY_DESCRIPTION,
        },
    )
    if not isinstance(created, dict) or not created.get("id"):
        raise PaperclipSeedError(f"Unexpected company create response: {created!r}")
    log.info(
        "created_company id=%s name=%s prefix=%s",
        created.get("id"),
        created.get("name"),
        created.get("issuePrefix"),
    )
    return created, True


def _ensure_agents(
    client: PaperclipClient,
    company_id: str,
    adapter_type: str,
    adapter_config: dict[str, Any],
) -> tuple[dict[str, dict[str, Any]], int, int]:
    existing_raw = client.get(f"/api/companies/{company_id}/agents")
    if not isinstance(existing_raw, list):
        raise PaperclipSeedError("GET /api/companies/:id/agents did not return a list")

    by_name: dict[str, dict[str, Any]] = {}
    for agent in existing_raw:
        if not isinstance(agent, dict):
            continue
        if agent.get("status") == "terminated":
            continue
        name = agent.get("name")
        if isinstance(name, str) and name not in by_name:
            by_name[name] = agent

    created_count = 0
    reused_count = 0
    for spec in AGENT_SPECS:
        manager_id: str | None = None
        if spec.manager_name is not None:
            manager = by_name.get(spec.manager_name)
            if manager is None or not manager.get("id"):
                raise PaperclipSeedError(
                    f"Manager {spec.manager_name!r} missing before creating {spec.name!r}"
                )
            manager_id = str(manager["id"])

        existing = by_name.get(spec.name)
        if existing is not None:
            reused_count += 1
            if existing.get("reportsTo") != manager_id:
                updated = client.patch(
                    f"/api/agents/{existing['id']}",
                    {"reportsTo": manager_id},
                )
                if isinstance(updated, dict):
                    by_name[spec.name] = updated
            continue

        payload: dict[str, Any] = {
            "name": spec.name,
            "role": spec.role,
            "title": spec.title,
            "icon": spec.icon,
            "reportsTo": manager_id,
            "capabilities": spec.capabilities,
            "adapterType": adapter_type,
            "adapterConfig": dict(adapter_config),
        }
        created = client.post(f"/api/companies/{company_id}/agents", payload)
        if not isinstance(created, dict) or not created.get("id"):
            raise PaperclipSeedError(f"Failed creating agent {spec.name!r}: {created!r}")
        by_name[spec.name] = created
        created_count += 1
        log.info("created_agent name=%s id=%s reports_to=%s", spec.name, created["id"], manager_id)

    return by_name, created_count, reused_count


def _ensure_goals(
    client: PaperclipClient,
    company_id: str,
    agents_by_name: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], int, int]:
    existing_raw = client.get(f"/api/companies/{company_id}/goals")
    if not isinstance(existing_raw, list):
        raise PaperclipSeedError("GET /api/companies/:id/goals did not return a list")
    by_title = {
        str(item["title"]): item
        for item in existing_raw
        if isinstance(item, dict) and item.get("title")
    }

    by_key: dict[str, dict[str, Any]] = {}
    created_count = 0
    reused_count = 0
    for spec in GOAL_SPECS:
        existing = by_title.get(spec.title)
        if existing is not None:
            by_key[spec.key] = existing
            reused_count += 1
            continue
        parent_id = str(by_key[spec.parent_key]["id"]) if spec.parent_key else None
        owner_agent = agents_by_name.get(spec.owner_agent_name)
        owner_agent_id = str(owner_agent["id"]) if owner_agent else None
        payload: dict[str, Any] = {
            "title": spec.title,
            "description": spec.description,
            "level": spec.level,
            "status": spec.status,
            "parentId": parent_id,
            "ownerAgentId": owner_agent_id,
        }
        created = client.post(f"/api/companies/{company_id}/goals", payload)
        if not isinstance(created, dict) or not created.get("id"):
            raise PaperclipSeedError(f"Failed creating goal {spec.title!r}: {created!r}")
        by_key[spec.key] = created
        by_title[spec.title] = created
        created_count += 1
        log.info("created_goal title=%s id=%s", spec.title, created["id"])

    return by_key, created_count, reused_count


def _ensure_projects(
    client: PaperclipClient,
    company_id: str,
    agents_by_name: dict[str, dict[str, Any]],
    goals_by_key: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], int, int]:
    existing_raw = client.get(f"/api/companies/{company_id}/projects")
    if not isinstance(existing_raw, list):
        raise PaperclipSeedError("GET /api/companies/:id/projects did not return a list")
    by_name = {
        str(item["name"]): item
        for item in existing_raw
        if isinstance(item, dict) and item.get("name")
    }

    by_key: dict[str, dict[str, Any]] = {}
    created_count = 0
    reused_count = 0
    for spec in PROJECT_SPECS:
        existing = by_name.get(spec.name)
        if existing is not None:
            by_key[spec.key] = existing
            reused_count += 1
            continue
        lead_agent = agents_by_name.get(spec.lead_agent_name)
        goal = goals_by_key.get(spec.goal_key)
        payload: dict[str, Any] = {
            "name": spec.name,
            "description": spec.description,
            "status": spec.status,
            "leadAgentId": str(lead_agent["id"]) if lead_agent else None,
            "goalIds": [str(goal["id"])] if goal else [],
            "icon": spec.icon,
            "color": spec.color,
            "targetDate": spec.target_date,
        }
        created = client.post(f"/api/companies/{company_id}/projects", payload)
        if not isinstance(created, dict) or not created.get("id"):
            raise PaperclipSeedError(f"Failed creating project {spec.name!r}: {created!r}")
        by_key[spec.key] = created
        by_name[spec.name] = created
        created_count += 1
        log.info("created_project name=%s id=%s", spec.name, created["id"])

    return by_key, created_count, reused_count


def _ensure_issues(
    client: PaperclipClient,
    company_id: str,
    agents_by_name: dict[str, dict[str, Any]],
    goals_by_key: dict[str, dict[str, Any]],
    projects_by_key: dict[str, dict[str, Any]],
    issue_specs: tuple[IssueSpec, ...],
) -> tuple[list[dict[str, Any]], int, int]:
    existing_raw = client.get(f"/api/companies/{company_id}/issues")
    if not isinstance(existing_raw, list):
        raise PaperclipSeedError("GET /api/companies/:id/issues did not return a list")
    by_title = {
        str(item["title"]): item
        for item in existing_raw
        if isinstance(item, dict) and item.get("title")
    }

    seeded: list[dict[str, Any]] = []
    created_count = 0
    reused_count = 0
    for spec in issue_specs:
        existing = by_title.get(spec.title)
        if existing is not None:
            seeded.append(existing)
            reused_count += 1
            continue
        project = projects_by_key.get(spec.project_key)
        goal = goals_by_key.get(spec.goal_key)
        assignee = agents_by_name.get(spec.assignee_agent_name)
        payload: dict[str, Any] = {
            "title": spec.title,
            "description": spec.description,
            "status": spec.status,
            "priority": spec.priority,
            "projectId": str(project["id"]) if project else None,
            "goalId": str(goal["id"]) if goal else None,
            "assigneeAgentId": str(assignee["id"]) if assignee else None,
        }
        created = client.post(f"/api/companies/{company_id}/issues", payload)
        if not isinstance(created, dict) or not created.get("id"):
            raise PaperclipSeedError(f"Failed creating issue {spec.title!r}: {created!r}")
        seeded.append(created)
        by_title[spec.title] = created
        created_count += 1
        log.info(
            "created_issue identifier=%s title=%s",
            created.get("identifier"),
            spec.title,
        )

    return seeded, created_count, reused_count


def _measure_org_tree(nodes: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (total_nodes, max_depth) for a Paperclip /org tree."""
    if not nodes:
        return 0, 0
    total = 0
    max_depth = 0

    def _walk(node: dict[str, Any], depth: int) -> None:
        nonlocal total, max_depth
        total += 1
        max_depth = max(max_depth, depth)
        reports = node.get("reports")
        if isinstance(reports, list):
            for child in reports:
                if isinstance(child, dict):
                    _walk(child, depth + 1)

    for root in nodes:
        if isinstance(root, dict):
            _walk(root, 1)
    return total, max_depth


def seed_institute(base_url: str = DEFAULT_BASE_URL) -> dict[str, Any]:
    client = PaperclipClient(base_url)
    health = client.get("/api/health")
    if not isinstance(health, dict) or health.get("status") != "ok":
        raise PaperclipSeedError(f"Paperclip health check failed at {client.base_url}: {health!r}")

    adapter_type, adapter_config = _select_adapter(client)
    company, company_created = _ensure_company(client)
    company_id = str(company["id"])

    agents_by_name, agents_created, agents_reused = _ensure_agents(
        client, company_id, adapter_type, adapter_config
    )
    goals_by_key, goals_created, goals_reused = _ensure_goals(client, company_id, agents_by_name)
    projects_by_key, projects_created, projects_reused = _ensure_projects(
        client, company_id, agents_by_name, goals_by_key
    )

    pilots = _load_real_pilot_summaries()
    issue_specs = _build_issue_specs(pilots)
    issues, issues_created, issues_reused = _ensure_issues(
        client, company_id, agents_by_name, goals_by_key, projects_by_key, issue_specs
    )

    org_tree = client.get(f"/api/companies/{company_id}/org")
    if not isinstance(org_tree, list):
        raise PaperclipSeedError("GET /api/companies/:id/org did not return a list")
    org_node_count, org_depth = _measure_org_tree(org_tree)

    return {
        "ok": True,
        "base_url": client.base_url,
        "company_id": company_id,
        "company_name": company.get("name"),
        "issue_prefix": company.get("issuePrefix"),
        "company_created": company_created,
        "adapter_type": adapter_type,
        "pilot_live_loaded": sorted(pilots.keys()),
        "agents": {
            "total": len(agents_by_name),
            "created": agents_created,
            "reused": agents_reused,
        },
        "org": {
            "root_count": len(org_tree),
            "node_count": org_node_count,
            "depth": org_depth,
        },
        "goals": {
            "total": len(goals_by_key),
            "created": goals_created,
            "reused": goals_reused,
        },
        "projects": {
            "total": len(projects_by_key),
            "created": projects_created,
            "reused": projects_reused,
        },
        "issues": {
            "total": len(issues),
            "created": issues_created,
            "reused": issues_reused,
            "identifiers": [item.get("identifier") for item in issues],
        },
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Idempotently seed Research Workbench Institute (RWB) into Paperclip 8090."
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"Loopback Paperclip base URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    args = _build_parser().parse_args(argv)
    try:
        result = seed_institute(base_url=args.base_url)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(
                f"Seeded {result['company_name']} ({result['issue_prefix']}, id={result['company_id']}): "
                f"agents={result['agents']['total']} (depth={result['org']['depth']}), "
                f"goals={result['goals']['total']}, projects={result['projects']['total']}, "
                f"issues={result['issues']['total']}"
            )
        return 0
    except PaperclipSeedError as exc:
        log.error("paperclip_seed_error err=%s", exc)
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
