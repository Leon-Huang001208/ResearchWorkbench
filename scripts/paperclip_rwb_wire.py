#!/usr/bin/env python3
"""Idempotent wiring of Research Workbench (RWB) capabilities into local Paperclip (127.0.0.1:8090).

Responsibilities (strictly scoped to 127.0.0.1:8090 and ~/.research-workbench/paperclip*):
1. Provision isolated read-only research workspace (~/.research-workbench/paperclip-workspace/)
   with CLAUDE.md, AGENTS.md, and optional project-level .mcp.json (0600).
2. Upgrade all 15 RWB Institute agents to verified `claude_local` / `antigravity_local` runtime
   pointing at the isolated workspace, clear stale verification errors, and resume paused agents.
3. Idempotently create/update all 171 RWB investment research Skills in Paperclip (6 core `rwb-*`
   MCP/PIT Skills + 165 offline builtin RWB capability catalog Skills) and bind them by role
   (`INSTITUTE_GROUP_TO_AGENTS`, preserving Paperclip builtin skills) via
   POST /api/agents/{agentId}/skills/sync.
4. Optionally register & install the native Paperclip `mcp_remote` connector pointing at
   RWB's local MCP endpoint (http://127.0.0.1:18088/api/research/paperclip/mcp) with Bearer
   secret ref when available.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import logging
import os
import re
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_PAPERCLIP_URL = "http://127.0.0.1:8090"
DEFAULT_WORKSPACE_DIR = Path.home() / ".research-workbench" / "paperclip-workspace"
DEFAULT_MCP_URL = "http://127.0.0.1:18088/api/research/paperclip/mcp"
DEFAULT_MCP_TOKEN_FILE = Path.home() / ".research-workbench" / "paperclip" / "rwb-mcp-token"
DEFAULT_COMPANY_PREFIX = "RWB"
DEFAULT_ANTIGRAVITY_ADAPTER_TYPE = "antigravity_local"
DEFAULT_ANTIGRAVITY_MODEL = "gemini-4-neon-high"
DEFAULT_ANTIGRAVITY_INDUSTRY_MODEL = "gemini-helium-high"
INDUSTRY_GROUP_AGENT_NAMES: frozenset[str] = frozenset(
    {
        "大科技研究员",
        "制造新能源研究员",
        "大消费研究员",
        "医药保健研究员",
        "能源基建研究员",
        "金融地产研究员",
    }
)
ANTIGRAVITY_ROLE_MODEL_MAP: dict[str, str] = {
    name: (
        DEFAULT_ANTIGRAVITY_INDUSTRY_MODEL
        if name in INDUSTRY_GROUP_AGENT_NAMES
        else DEFAULT_ANTIGRAVITY_MODEL
    )
    for name in (
        "投委会总编",
        "宏观经济首席",
        "地缘政策首席",
        "策略与资金流首席",
        "固收与黄金大宗首席",
        "金工量化首席",
        "产业研究总监",
        "买方独立红队首席",
        "Skill 与工具进化官",
        "大科技研究员",
        "制造新能源研究员",
        "大消费研究员",
        "医药保健研究员",
        "能源基建研究员",
        "金融地产研究员",
    )
}
DEFAULT_ANTIGRAVITY_ADAPTER_DIR = (
    Path(__file__).resolve().parents[1] / "adapters" / "paperclip-antigravity"
)
SUPPORTED_CLI_ADAPTERS = ("claude_local", "antigravity_local")
PRESERVED_ADAPTER_CONFIG_KEYS = (
    "paperclipSkillSync",
    "instructionsFilePath",
    "instructionsRootPath",
    "instructionsEntryFile",
    "instructionsBundleMode",
)
DEFAULT_RWB_PYTHON = sys.executable
DEFAULT_TOOL_CLI_PATH = str(Path(__file__).resolve().parent / "rwb_research_tool.py")

FORBIDDEN_PORTS = frozenset({8088, 8443, 8097})
FORBIDDEN_ROOTS = (Path.home() / ".paperclip",)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})

ALL_AGENT_NAMES: tuple[str, ...] = (
    "投委会总编",
    "宏观经济首席",
    "地缘政策首席",
    "策略与资金流首席",
    "固收与黄金大宗首席",
    "金工量化首席",
    "产业研究总监",
    "买方独立红队首席",
    "Skill 与工具进化官",
    "大科技研究员",
    "制造新能源研究员",
    "大消费研究员",
    "医药保健研究员",
    "能源基建研究员",
    "金融地产研究员",
)

INSTITUTE_GROUP_TO_AGENTS: dict[str, tuple[str, ...]] = {
    "common": ALL_AGENT_NAMES,
    "macro": ("投委会总编", "宏观经济首席"),
    "geopolitics": ("投委会总编", "地缘政策首席"),
    "strategy": ("投委会总编", "策略与资金流首席", "产业研究总监"),
    "fixed_income": ("投委会总编", "固收与黄金大宗首席"),
    "quant": ("投委会总编", "金工量化首席", "买方独立红队首席"),
    "tech": ("产业研究总监", "大科技研究员"),
    "manufacturing": ("产业研究总监", "制造新能源研究员"),
    "consumer": ("产业研究总监", "大消费研究员"),
    "healthcare": ("产业研究总监", "医药保健研究员"),
    "energy_materials": ("产业研究总监", "能源基建研究员"),
    "financials": ("产业研究总监", "金融地产研究员"),
    "investors": ("投委会总编", "买方独立红队首席", "Skill 与工具进化官"),
}
DEFAULT_INSTITUTE_FALLBACK_AGENTS: tuple[str, ...] = ("投委会总编",)
PAPERCLIP_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SKILL_TAGLINE_MAX_LEN = 120
SKILL_DIFF_MAX_WORKERS = 12

STALE_ADAPTER_CONFIG_KEYS = frozenset({"model", "provider", "codexPermissionMode"})

log = logging.getLogger("scripts.paperclip_rwb_wire")


class PaperclipWireError(RuntimeError):
    """Fail-closed error raised during Paperclip RWB capability wiring."""


@dataclass(frozen=True, slots=True)
class RwbSkillSpec:
    slug: str
    name: str
    tagline: str
    description: str
    categories: tuple[str, ...]
    target_agents: tuple[str, ...]
    body_markdown: str
    institute_group: str = "core"
    source_kind: str = "rwb_core"

    def render_markdown(self) -> str:
        safe_desc = (
            " ".join(self.description.splitlines())
            .strip()
            .replace("\\", "\\\\")
            .replace('"', '\\"')
        )
        return (
            "---\n"
            f"name: {self.name}\n"
            f'description: "{safe_desc}"\n'
            "---\n\n"
            f"{self.body_markdown.strip()}\n"
        )


RWB_SKILL_SPECS: tuple[RwbSkillSpec, ...] = (
    RwbSkillSpec(
        slug="rwb-workdisk-pit",
        name="rwb-workdisk-pit",
        tagline="WorkDisk 数据湖与严格 PIT 零前视取数规范",
        description=(
            "全员公有：WorkDisk 本地投研数据湖目录检索、严格 T-1 PIT 零前视截断与"
            "数据溯源规范（所有结论必须注明真实数据源与 as_of 日期）。"
        ),
        categories=("rwb-research", "pit-data"),
        target_agents=ALL_AGENT_NAMES,
        body_markdown="""# RWB WorkDisk 数据湖与严格 PIT 零前视取数规范

## 适用范围
全研究所 15 位研究员通用底座技能。在引用任何行情、指数、ETF 份额、利率曲线、宏观序列或回测结果前必须遵循本规范。

## 标准取数入口（优先 MCP，备选只读 CLI）
1. **MCP 工具优先**：调用已挂载的 `rwb-research-mcp` 服务中的：
   - `rwb_workdisk_catalog`：列举 WorkDisk 本地数据湖真实 Parquet/CSV 表、覆盖区间、行数与最新 `as_of`。
   - `rwb_query_ohlcv` / `rwb_query_macro` / `rwb_query_national_etf_flow`：按严格 PIT 截止日查询真实行情、宏观利率与国家队宽基 ETF 资金流序列。
2. **本机只读 CLI 备选**：
   ```bash
   python3 scripts/rwb_research_tool.py call rwb_workdisk_catalog --args '{}'
   ```

## 强制 PIT 与证据纪律
- **严格 T-1 截断**：任何信号、估值、宏观或资金流因子在 `T` 日决策时仅允许读取 `<= T-1` 已落盘可观察数据，严禁使用未来收盘价、未来重修宏观值或事后复权泄漏。
- **双源标明**：所有结论必须显式写出 `data_source`（文件/表名或工具名）、`date_range` / `as_of` 与 `rows_used`。
- **缺数诚实**：WorkDisk 缺失某标的数据时直接回报 `missing_data`，严禁脑补或编造历史数字。
- **只读边界**：严格遵守 `live_execution_enabled=0`，严禁修改主代码仓或触发任何外部写操作。
""",
    ),
    RwbSkillSpec(
        slug="rwb-f5-structure-timing",
        name="rwb-f5-structure-timing",
        tagline="F5 0-Token 确定性 K 线结构、筹码压力与历史胜率白盒穿透",
        description=(
            "全员公有：使用 RWB 0-Token 确定性 F5 引擎执行 K 线趋势结构、前高套牢筹码压力区、"
            "缩量洗盘与右侧共振信号的白盒穿透核验。"
        ),
        categories=("rwb-research", "f5-technical"),
        target_agents=ALL_AGENT_NAMES,
        body_markdown="""# F5 0-Token 确定性 K 线结构与筹码白盒穿透

## 核心原则
技术结构与筹码分布必须由确定性算法白盒计算（0-Token），严禁凭主观目测或记忆编造支撑位、压力位与历史胜率。

## 标准调用方式
- **MCP 工具**：调用 `rwb_f5_kline_annotate`，参数示例：
  `{"symbol": "510300.SH", "lookback_bars": 250}`
- **只读 CLI**：
  ```bash
  python3 scripts/rwb_research_tool.py call rwb_f5_kline_annotate \\
    --args '{"symbol": "510300.SH"}'
  ```

## 分析检查清单
1. **结构定性**：确认当前所处均线结构、波段高低点序列与区间震荡/趋势状态。
2. **套牢筹码与密集成交区**：识别上方强压力带、下方关键承接带及距现价幅度。
3. **量价与洗盘共振**：核对缩量回踩与放量突破是否同步，警惕无量假突破与高位放量滞涨。
4. **跨维度交叉校验**：宽基标的需结合国家队 ETF 净申赎（`rwb-national-team-etf`）与市场土壤状态，行业标的需结合基本面景气度。
""",
    ),
    RwbSkillSpec(
        slug="rwb-pilot-evolution-lab",
        name="rwb-pilot-evolution-lab",
        tagline="Pilot A/B 自进化实证与锁仓 Vault 盲考纪律",
        description=(
            "专题核心：Pilot A（中证红利 PIT）与 Pilot B（国家队宽基 ETF 资金流）"
            "自进化实证复现、三段切分与锁仓金库（Vault）盲考晋级纪律。"
        ),
        categories=("rwb-research", "quant-evolution"),
        target_agents=(
            "投委会总编",
            "金工量化首席",
            "策略与资金流首席",
            "买方独立红队首席",
            "Skill 与工具进化官",
        ),
        body_markdown="""# Pilot A/B 自进化实证与锁仓 Vault 盲考纪律

## 三段切分与不可逆盲考
- **Train / Validation / Locked Vault**：所有参数探索与特征迭代严格限定在 Train/Validation；Vault 锁仓期仅用于最终盲考评估，严禁根据 Vault 表现反调参数。
- **诚实淘汰规则**：
  - Pilot A（中证红利 H00922）：V3 在锁仓期跑输买入持有（BH）时，严禁包装晋级，必须诚实留观察池。
  - Pilot B（国家队宽基 ETF）：V2 在验证期领先但锁仓期过拟合淘汰；仅认可锁仓期回撤显著改善且逻辑稳健的 V3 候选。

## 标准工具调用
- `rwb_run_pilot_a_dividend`：运行/拉取 Pilot A 中证红利 PIT 确定性实证结果。
- `rwb_run_pilot_b_national_etf`：运行/拉取 Pilot B 国家队宽基 ETF 锁仓实证结果。
- `rwb_institute_pit_audit`：对策略文本/代码逻辑执行 PIT 前视偏差与锁仓纪律静态审计。
- 输出必须同时列示：年化收益（vs V1 / BH）、最大回撤（vs BH 改善 pp）、胜率、换手/暴露度、`rows_used` 与 `vault_locked=true`。
""",
    ),
    RwbSkillSpec(
        slug="rwb-national-team-etf",
        name="rwb-national-team-etf",
        tagline="国家队 8 大宽基 ETF 份额净申赎与护盘节奏",
        description=(
            "专题核心：跟踪 510300/510050/510500/159915 等 8 大宽基 ETF 日频份额（FEZS 折算清洗）、"
            "非对称防飞刀护盘识别与高位集中赎回降温预警。"
        ),
        categories=("rwb-research", "etf-flow"),
        target_agents=(
            "投委会总编",
            "策略与资金流首席",
            "宏观经济首席",
            "金工量化首席",
        ),
        body_markdown="""# 国家队 8 大宽基 ETF 份额净申赎与护盘节奏

## 监测标的与数据清洗
- 覆盖沪深 300、上证 50、中证 500、中证 1000、创业板等 8 只代表性宽基 ETF（`etf_shares_pit.parquet`）。
- 必须使用 **FEZS 份额折算清洗**，剔除分拆/合并导致的伪申购尖峰，并遵循严格 T-1 可得性。

## 非对称信号框架
1. **底部护盘与防飞刀滞回**：仅在连续净申购放量且市场微观止跌结构确认时视为有效护盘，避免在单日恐慌急跌中盲目接飞刀。
2. **高位集中赎回降温**：当宽基 ETF 连续出现异常净赎回叠加市场过热土壤时，触发仓位降温与风格防御预警。
3. **标准实证工具**：调用 `rwb_query_national_etf_flow`、`rwb_run_pilot_b_national_etf` 与 `rwb_workdisk_catalog` 获取最新宽基净申赎、锁仓实证和底层表 `as_of`。
""",
    ),
    RwbSkillSpec(
        slug="rwb-gold-macro-rates",
        name="rwb-gold-macro-rates",
        tagline="美债实际利率、中美利差与黄金防御盾框架",
        description=(
            "专题核心：中美国债 5Y/10Y 收益率曲线、美债实际利率锚、上金所 AU0 黄金溢价与"
            "红利股息利差跨资产防御配置框架。"
        ),
        categories=("rwb-research", "macro-rates-gold"),
        target_agents=(
            "投委会总编",
            "固收与黄金大宗首席",
            "宏观经济首席",
            "地缘政策首席",
        ),
        body_markdown="""# 美债实际利率、中美利差与黄金防御盾框架

## 跨资产监测维度
1. **中美国债收益率曲线**：调用 `rwb_query_macro` 追踪 5Y/10Y 中债与美债收益率及中美利差边际变化（`rates_daily.csv` 等 WorkDisk 序列）。
2. **实际利率与黄金锚**：结合美债实际利率、央行购金节奏、地缘避险与上金所 AU0 现货溢价，评估黄金防御盾性价比。
3. **权益防御与股息利差**：将中证红利股息率与国内 10Y 国债收益率之差纳入拥挤度与防御切换参考，并与 `rwb_run_pilot_a_dividend` 实证保持一致。

## 输出规范
任何宏观与大宗研判必须区分：事实数据（标明 `as_of` 与来源）、传导机制假设与失效触发条件（证伪阈值）。
""",
    ),
    RwbSkillSpec(
        slug="rwb-redteam-pit-audit",
        name="rwb-redteam-pit-audit",
        tagline="买方反证审计、前视/过拟合否决与 Skill 版本迭代沉淀",
        description=(
            "独立制衡：执行买方红队反证审计、T-1 前视泄漏排查、锁仓过拟合一票否决，"
            "并将复盘教训与失效模式沉淀为研究所可复用 Skill 版本迭代。"
        ),
        categories=("rwb-research", "redteam-governance"),
        target_agents=(
            "投委会总编",
            "买方独立红队首席",
            "Skill 与工具进化官",
        ),
        body_markdown="""# 买方反证审计、前视/过拟合否决与 Skill 进化沉淀

## 红队一票否决清单（任一命中即驳回）
1. **前视偏差（Look-ahead Bias）**：使用 T 日收盘后才可得的数据做 T 日决策，或未对财报/宏观修订值做 PIT 截断。
2. **锁仓泄漏（Vault Snooping）**：利用 Vault 盲考结果回头修改超参数、阈值或特征选择。
3. **隐瞒跑输（Cherry-Picking）**：只汇报有利子区间或隐藏相对基准（BH）的跑输/回撤恶化。
4. **不可复现（Missing Provenance）**：未提供真实 WorkDisk 表名、工具名、`as_of` 与样本行数。

## Skill 沉淀闭环
- 每次提交审计前先调用 `rwb_institute_pit_audit` 执行自动化前视/锁仓静态核验。
- 每次红队否决或策略复盘后，由 **Skill 与工具进化官** 提炼最小可复用规则（触发条件、反例、检查步骤），更新对应投研 Skill 并在 Issue 中留下可追溯审计记录。
""",
    ),
)

WORKSPACE_CLAUDE_MD = f"""# Research Workbench (RWB) 隔离只读投研工作区

本目录（`{DEFAULT_WORKSPACE_DIR}`）是 Paperclip 投研研究所（RWB）全部 15 位研究员的**专用隔离只读投研工作区**。

## 1. 安全红线（必须严格遵守）
- **只读投研模式**：`live_execution_enabled=0`。严禁执行任何实盘下单、账户交易、资金划转或外部写入操作。
- **代码仓隔离**：严禁修改、删除或向主代码仓库或生产运行时目录写入任何文件。
- **产物边界**：研究笔记、临时数据核对稿仅可放在本工作区或提交到 Paperclip Issue/Comment。

## 2. 真实数据获取规范（优先 MCP，备选只读 CLI）
- **首选 `rwb-research-mcp` MCP 工具**（已挂载于 Paperclip Connector 与本工作区 `.mcp.json`）：
  - WorkDisk 数据湖目录、行情与宏观查询（`rwb_workdisk_catalog`、`rwb_query_ohlcv`、`rwb_query_macro`、`rwb_query_national_etf_flow`）
  - F5 0-Token 确定性 K 线与筹码标注（`rwb_f5_kline_annotate`）
  - Pilot A/B 严格 PIT 锁仓实证与红队审计（`rwb_run_pilot_a_dividend`、`rwb_run_pilot_b_national_etf`、`rwb_institute_pit_audit`）
- **本机只读 CLI 备选**：
  ```bash
  {DEFAULT_RWB_PYTHON} {DEFAULT_TOOL_CLI_PATH} call <tool> --args '{{}}'
  ```

## 3. 投研证据与 PIT 纪律
- 所有数据结论必须明确注明**真实数据源**（表名/文件名或工具名）与 **`as_of` 日期**。
- 严格执行 **T-1 PIT 零前视**与**锁仓 Vault 盲考**纪律；数据缺失或策略跑输基准时必须如实汇报，严禁编造或包装。
"""

WORKSPACE_AGENTS_MD = f"""# AGENTS.md · 投研研究所 (RWB) 只读工作区准则

- **运行模式**：只读投研模式（`live_execution_enabled=0`），严禁修改主代码仓或触发任何实盘/外部写操作。
- **优先取数通道**：
  1. 已挂载的 `rwb-research-mcp` MCP 工具（Claude / Paperclip Connector）；
  2. 本机只读 CLI（Antigravity `agy` 与所有本地 Agent 均可直接调用）：
     ```bash
     {DEFAULT_RWB_PYTHON} {DEFAULT_TOOL_CLI_PATH} list
     {DEFAULT_RWB_PYTHON} {DEFAULT_TOOL_CLI_PATH} call <tool> --args '{{}}'
     ```
- **RWB 8 大只读投研工具清单**：
  1. `rwb_workdisk_catalog`：列举 WorkDisk 本地数据湖真实表、区间与最新 `as_of`。
  2. `rwb_query_ohlcv`：按严格 PIT `as_of` 查询指数/ETF/股票日频行情（如 `{{"symbol": "510300.SH", "as_of": "2024-12-31", "limit": 20}}`）。
  3. `rwb_query_macro`：查询中美国债收益率及宏观序列（如 `{{"series_prefix": "US_BOND", "as_of": "2024-12-31", "limit": 10}}`）。
  4. `rwb_query_national_etf_flow`：查询国家队 8 大宽基 ETF 份额净申赎与护盘节奏。
  5. `rwb_f5_kline_annotate`：执行 F5 0-Token 确定性 K 线结构与套牢筹码压力区白盒穿透。
  6. `rwb_run_pilot_a_dividend`：运行/拉取 Pilot A（中证红利 H00922 PIT 锁仓实证）。
  7. `rwb_run_pilot_b_national_etf`：运行/拉取 Pilot B（国家队宽基 ETF 锁仓实证）。
  8. `rwb_institute_pit_audit`：执行 T-1 前视偏差、锁仓纪律与成本假设静态审计。
- **确定性证据**：涉及 WorkDisk 数据湖、Pilot A/B 自进化实证或 F5 确定性 K 线结构时，必须实时调用上述只读工具获取真实输出，并在结论中显式标注**真实来源**与 **`as_of`**。
- **分工与红队制衡**：总量研究、六大产业组、买方独立红队与 Skill 进化官按各自绑定的 RWB 专属 Skills 协同运作；任何策略结论须经红队反过拟合与 PIT 审查。
"""


def _configure_logging() -> None:
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    log.propagate = False
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(handler)


def _validate_loopback_url(url: str, *, label: str) -> str:
    parsed = urllib.parse.urlsplit(url.rstrip("/"))
    if parsed.scheme not in {"http", "https"}:
        raise PaperclipWireError(f"Unsupported URL scheme for {label}: {url!r}")
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        raise PaperclipWireError(f"Refusing non-loopback target for {label}: {url!r}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if port in FORBIDDEN_PORTS:
        raise PaperclipWireError(
            f"Refusing forbidden port {port} for {label} (forbidden={sorted(FORBIDDEN_PORTS)})"
        )
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{host}:{port}{path}"


def _validate_workspace_dir(workspace_dir: Path) -> Path:
    resolved = workspace_dir.expanduser().resolve()
    for forbidden_root in FORBIDDEN_ROOTS:
        f_resolved = forbidden_root.expanduser().resolve()
        if resolved == f_resolved or f_resolved in resolved.parents:
            raise PaperclipWireError(
                f"Refusing forbidden workspace directory {resolved} (overlaps {f_resolved})"
            )
    return resolved


class PaperclipClient:
    """Minimal stdlib JSON HTTP client for local Paperclip API."""

    def __init__(self, base_url: str, timeout: float = 20.0) -> None:
        self.base_url = _validate_loopback_url(base_url, label="paperclip_url")
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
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
            raise PaperclipWireError(
                f"HTTP {exc.code} {method} {path} failed: {body[:800]}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            raise PaperclipWireError(f"Request {method} {path} failed: {exc}") from exc

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def post(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        return self.request("POST", path, payload if payload is not None else {})

    def patch(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request("PATCH", path, payload)

    def put(self, path: str, payload: dict[str, Any]) -> Any:
        return self.request("PUT", path, payload)

    def batch_get_skill_files(
        self,
        company_id: str,
        skill_ids: list[str],
        *,
        file_path: str = "SKILL.md",
        max_workers: int = SKILL_DIFF_MAX_WORKERS,
    ) -> dict[str, str | None]:
        """Fetch SKILL.md for many skills concurrently via keep-alive loopback connections."""
        if not skill_ids:
            return {}

        parsed = urllib.parse.urlsplit(self.base_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        base_prefix = parsed.path.rstrip("/")
        use_https = parsed.scheme == "https"
        encoded_path = urllib.parse.quote(file_path, safe="")

        tls = threading.local()
        conns_lock = threading.Lock()
        all_conns: list[http.client.HTTPConnection] = []

        def _get_conn() -> http.client.HTTPConnection:
            conn: http.client.HTTPConnection | None = getattr(tls, "conn", None)
            if conn is None:
                conn = (
                    http.client.HTTPSConnection(host, port, timeout=self.timeout)
                    if use_https
                    else http.client.HTTPConnection(host, port, timeout=self.timeout)
                )
                tls.conn = conn
                with conns_lock:
                    all_conns.append(conn)
            return conn

        def _reset_conn() -> None:
            conn: http.client.HTTPConnection | None = getattr(tls, "conn", None)
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
                tls.conn = None

        def _fetch_one(skill_id: str) -> tuple[str, str | None]:
            req_path = (
                f"{base_prefix}/api/companies/{company_id}/skills/{skill_id}"
                f"/files?path={encoded_path}"
            )
            for attempt in range(2):
                try:
                    conn = _get_conn()
                    conn.request("GET", req_path, headers={"Accept": "application/json"})
                    resp = conn.getresponse()
                    raw = resp.read().decode("utf-8", errors="replace")
                    if resp.status != 200:
                        return skill_id, None
                    detail = json.loads(raw) if raw.strip() else None
                    if isinstance(detail, dict) and isinstance(detail.get("content"), str):
                        return skill_id, detail["content"]
                    return skill_id, None
                except (http.client.HTTPException, OSError, TimeoutError, json.JSONDecodeError):
                    _reset_conn()
                    if attempt == 1:
                        return skill_id, None
            return skill_id, None

        worker_count = max(1, min(max_workers, len(skill_ids)))
        try:
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                return dict(executor.map(_fetch_one, skill_ids))
        finally:
            for conn in all_conns:
                try:
                    conn.close()
                except OSError:
                    pass


def _build_catalog_tagline(display_name: str, group_label: str) -> str:
    clean_name = " ".join(display_name.splitlines()).strip()
    clean_group = " ".join(group_label.splitlines()).strip()
    if clean_group and clean_group not in clean_name:
        candidate = f"{clean_name} · {clean_group}"
    else:
        candidate = clean_name
    return candidate[:SKILL_TAGLINE_MAX_LEN]


def load_rwb_catalog_skill_specs() -> tuple[RwbSkillSpec, ...]:
    """Load all builtin RWB capability-module Skills offline (no 18088 HTTP dependency)."""
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    try:
        from app.research_web.capabilities.institute import resolve_institute_metadata
        from app.research_web.capabilities.packages import frontmatter
        from app.research_web.capabilities.seeds import seed_packages
    except Exception as exc:
        raise PaperclipWireError(f"Failed importing RWB offline capability catalog: {exc}") from exc

    # Redirect stdout to stderr while building seed packages so incidental structlog
    # output never corrupts `--json` stdout.
    with contextlib.redirect_stdout(sys.stderr):
        raw_packages = seed_packages()

    specs: list[RwbSkillSpec] = []
    seen_slugs: set[str] = set()
    for cid, draft in raw_packages:
        if not isinstance(draft, dict) or draft.get("kind") != "skill":
            continue
        slug = str(cid).strip()
        if not PAPERCLIP_SLUG_RE.fullmatch(slug):
            raise PaperclipWireError(f"Invalid Paperclip skill slug in RWB catalog: {slug!r}")
        if slug in seen_slugs:
            raise PaperclipWireError(f"Duplicate RWB catalog skill slug detected: {slug!r}")
        seen_slugs.add(slug)

        metadata = draft.get("metadata") if isinstance(draft.get("metadata"), dict) else {}
        display_name = str(metadata.get("name") or slug).strip()
        category = str(metadata.get("category") or "").strip()
        raw_instructions = str(draft.get("instructions") or "").strip()
        if not raw_instructions:
            raise PaperclipWireError(f"RWB catalog skill {slug!r} has empty SKILL.md instructions")

        fm_header, body = frontmatter(raw_instructions)
        body_markdown = body.strip() if body.strip() else raw_instructions
        raw_desc = (
            str(metadata.get("description") or "").strip()
            or str(fm_header.get("description") or "").strip()
            or display_name
        )
        description = " ".join(raw_desc.splitlines()).strip()

        institute_meta = resolve_institute_metadata(slug, kind="skill", category=category)
        group = str(institute_meta.get("institute_group") or "common")
        group_label = str(institute_meta.get("institute_group_label") or group)
        target_agents = INSTITUTE_GROUP_TO_AGENTS.get(group, DEFAULT_INSTITUTE_FALLBACK_AGENTS)
        tagline = _build_catalog_tagline(display_name, group_label)

        specs.append(
            RwbSkillSpec(
                slug=slug,
                name=slug,
                tagline=tagline,
                description=description,
                categories=("rwb-catalog", f"group-{group}"),
                target_agents=target_agents,
                body_markdown=body_markdown,
                institute_group=group,
                source_kind="rwb_catalog",
            )
        )

    if not specs:
        raise PaperclipWireError("RWB offline capability catalog returned zero builtin Skills")
    return tuple(specs)


def build_all_rwb_skill_specs() -> tuple[RwbSkillSpec, ...]:
    """Merge the 6 core `rwb-*` MCP/PIT Skills with all offline RWB capability-module Skills."""
    catalog_specs = load_rwb_catalog_skill_specs()
    core_slugs = {spec.slug for spec in RWB_SKILL_SPECS}
    collisions = [spec.slug for spec in catalog_specs if spec.slug in core_slugs]
    if collisions:
        raise PaperclipWireError(
            f"Slug collision between core RWB skills and catalog skills: {collisions}"
        )
    return (*RWB_SKILL_SPECS, *catalog_specs)


def _write_text_idempotent(path: Path, content: str, *, mode: int | None = None) -> str:
    existed = path.is_file()
    if existed:
        try:
            current = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise PaperclipWireError(f"Failed reading {path}: {exc}") from exc
        if current == content:
            if mode is not None:
                os.chmod(path, mode)
            return "unchanged"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        if mode is not None:
            os.chmod(path, mode)
    except OSError as exc:
        raise PaperclipWireError(f"Failed writing {path}: {exc}") from exc
    return "updated" if existed else "created"


def _provision_workspace(
    workspace_dir: Path,
    *,
    mcp_url: str | None = None,
    mcp_token: str | None = None,
) -> dict[str, Any]:
    resolved = _validate_workspace_dir(workspace_dir)
    resolved.mkdir(parents=True, exist_ok=True)

    claude_status = _write_text_idempotent(resolved / "CLAUDE.md", WORKSPACE_CLAUDE_MD)
    agents_status = _write_text_idempotent(resolved / "AGENTS.md", WORKSPACE_AGENTS_MD)

    mcp_json_status = "skipped_no_token"
    mcp_json_mode: str | None = None
    mcp_json_path = resolved / ".mcp.json"
    if mcp_url and mcp_token:
        validated_mcp_url = _validate_loopback_url(mcp_url, label="mcp_url")
        mcp_payload = {
            "mcpServers": {
                "rwb-research-mcp": {
                    "type": "http",
                    "url": validated_mcp_url,
                    "headers": {
                        "Authorization": f"Bearer {mcp_token}",
                    },
                }
            }
        }
        rendered = json.dumps(mcp_payload, ensure_ascii=False, indent=2) + "\n"
        mcp_json_status = _write_text_idempotent(mcp_json_path, rendered, mode=0o600)
        mcp_json_mode = oct(stat.S_IMODE(mcp_json_path.stat().st_mode))

    log.info(
        "workspace_provisioned dir=%s claude_md=%s agents_md=%s mcp_json=%s",
        resolved,
        claude_status,
        agents_status,
        mcp_json_status,
    )
    return {
        "path": str(resolved),
        "claude_md": claude_status,
        "agents_md": agents_status,
        "mcp_json": mcp_json_status,
        "mcp_json_mode": mcp_json_mode,
    }


def _resolve_company(
    client: PaperclipClient,
    *,
    company_id: str | None = None,
    company_prefix: str = DEFAULT_COMPANY_PREFIX,
) -> dict[str, Any]:
    companies = client.get("/api/companies")
    if not isinstance(companies, list):
        raise PaperclipWireError("GET /api/companies did not return a list")
    for comp in companies:
        if not isinstance(comp, dict):
            continue
        if company_id and comp.get("id") == company_id:
            return comp
        if not company_id and comp.get("issuePrefix") == company_prefix:
            return comp
    raise PaperclipWireError(
        f"Target company not found (company_id={company_id!r}, prefix={company_prefix!r})"
    )


def _list_active_agents(client: PaperclipClient, company_id: str) -> list[dict[str, Any]]:
    raw = client.get(f"/api/companies/{company_id}/agents")
    if not isinstance(raw, list):
        raise PaperclipWireError("GET /api/companies/:companyId/agents did not return a list")
    return [a for a in raw if isinstance(a, dict) and a.get("status") != "terminated"]


def _ensure_antigravity_adapter(
    client: PaperclipClient,
    adapter_dir: Path = DEFAULT_ANTIGRAVITY_ADAPTER_DIR,
) -> dict[str, Any]:
    resolved_dir = adapter_dir.expanduser().resolve()
    if not (resolved_dir / "package.json").is_file():
        raise PaperclipWireError(
            f"Antigravity external adapter package.json not found under {resolved_dir}"
        )

    adapters = client.get("/api/adapters")
    if not isinstance(adapters, list):
        raise PaperclipWireError("GET /api/adapters did not return a list")

    existing = next(
        (
            item
            for item in adapters
            if isinstance(item, dict) and item.get("type") == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE
        ),
        None,
    )

    action = "installed"
    if existing is not None and existing.get("source") == "external":
        try:
            client.post(f"/api/adapters/{DEFAULT_ANTIGRAVITY_ADAPTER_TYPE}/reload", {})
            action = "reloaded"
        except PaperclipWireError as exc:
            log.warning("antigravity_reload_failed_reinstalling err=%s", exc)
            client.post(
                "/api/adapters/install",
                {"packageName": str(resolved_dir), "isLocalPath": True},
            )
            action = "reinstalled"
    else:
        client.post(
            "/api/adapters/install",
            {"packageName": str(resolved_dir), "isLocalPath": True},
        )
        action = "installed"

    refreshed = client.get("/api/adapters")
    if not isinstance(refreshed, list):
        raise PaperclipWireError("GET /api/adapters after install did not return a list")
    row = next(
        (
            item
            for item in refreshed
            if isinstance(item, dict) and item.get("type") == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE
        ),
        None,
    )
    if (
        not isinstance(row, dict)
        or row.get("loaded") is not True
        or row.get("source") != "external"
        or int(row.get("modelsCount") or 0) < 20
    ):
        raise PaperclipWireError(
            f"Antigravity adapter verification failed after {action}: "
            f"{json.dumps(row, ensure_ascii=False)}"
        )

    log.info(
        "antigravity_adapter_ready action=%s models=%s version=%s",
        action,
        row.get("modelsCount"),
        row.get("version"),
    )
    return {
        "status": "registered",
        "action": action,
        "type": row.get("type"),
        "source": row.get("source"),
        "loaded": row.get("loaded"),
        "modelsCount": row.get("modelsCount"),
        "version": row.get("version"),
        "packageDir": str(resolved_dir),
    }


def _verify_adapter_env(
    client: PaperclipClient,
    company_id: str,
    adapter_type: str,
    workspace_dir: Path,
    *,
    model: str | None = None,
) -> dict[str, Any]:
    adapter_cfg: dict[str, Any] = {"cwd": str(workspace_dir)}
    if model:
        adapter_cfg["model"] = model
    resp = client.post(
        f"/api/companies/{company_id}/adapters/{adapter_type}/test-environment",
        {"adapterConfig": adapter_cfg},
    )
    if not isinstance(resp, dict) or resp.get("status") != "pass":
        raise PaperclipWireError(
            f"{adapter_type} environment test did not pass: {json.dumps(resp, ensure_ascii=False)}"
        )
    log.info("adapter_env_verified adapter=%s status=%s", adapter_type, resp.get("status"))
    return resp


def _verify_claude_local_env(
    client: PaperclipClient,
    company_id: str,
    workspace_dir: Path,
) -> dict[str, Any]:
    return _verify_adapter_env(client, company_id, "claude_local", workspace_dir)


def _agent_is_clean_claude(agent: dict[str, Any], workspace_dir: Path) -> bool:
    cfg = agent.get("adapterConfig")
    if not isinstance(cfg, dict):
        return False
    if agent.get("adapterType") != "paperclip_runner":
        return False
    if cfg.get("provider") != "acpx" or cfg.get("acpxAgent") != "claude":
        return False
    if cfg.get("cwd") != str(workspace_dir):
        return False
    return cfg.get("model") != "gpt-6.1-sol"


def _agent_is_clean_antigravity(
    agent: dict[str, Any],
    workspace_dir: Path,
    *,
    expected_model: str | None = None,
) -> bool:
    cfg = agent.get("adapterConfig")
    if not isinstance(cfg, dict):
        return False
    if agent.get("adapterType") != DEFAULT_ANTIGRAVITY_ADAPTER_TYPE:
        return False
    if cfg.get("cwd") != str(workspace_dir):
        return False
    if expected_model and cfg.get("model") != expected_model:
        return False
    return bool(cfg.get("model"))


def _agent_needs_adapter_upgrade(
    agent: dict[str, Any],
    workspace_dir: Path,
    *,
    target_adapter: str | None = None,
    target_model: str | None = None,
) -> bool:
    if target_adapter == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE:
        return not _agent_is_clean_antigravity(
            agent,
            workspace_dir,
            expected_model=target_model or DEFAULT_ANTIGRAVITY_MODEL,
        )
    if target_adapter == "claude_local":
        return not _agent_is_clean_claude(agent, workspace_dir)
    # Default preservation mode: accept either clean claude_local or clean antigravity_local.
    return not (
        _agent_is_clean_claude(agent, workspace_dir)
        or _agent_is_clean_antigravity(agent, workspace_dir)
    )


def _preserved_adapter_fields(existing_cfg: Any) -> dict[str, Any]:
    if not isinstance(existing_cfg, dict):
        return {}
    preserved: dict[str, Any] = {}
    for key in PRESERVED_ADAPTER_CONFIG_KEYS:
        if key in existing_cfg and existing_cfg[key] is not None:
            preserved[key] = existing_cfg[key]
    return preserved


def _resolve_antigravity_model_for_agent(agent_name: str, explicit_model: str | None) -> str:
    if explicit_model:
        return explicit_model
    return ANTIGRAVITY_ROLE_MODEL_MAP.get(agent_name, DEFAULT_ANTIGRAVITY_MODEL)


def _upgrade_and_resume_agents(
    client: PaperclipClient,
    company_id: str,
    workspace_dir: Path,
    *,
    target_adapter: str | None = None,
    target_model: str | None = None,
    target_agent_names: tuple[str, ...] | None = None,
    verify_timeout_sec: float = 45.0,
) -> dict[str, Any]:
    if target_adapter is not None and target_adapter not in SUPPORTED_CLI_ADAPTERS:
        raise PaperclipWireError(
            f"Unsupported target adapter {target_adapter!r}; expected one of {SUPPORTED_CLI_ADAPTERS}"
        )

    agents = _list_active_agents(client, company_id)
    target_name_set = set(target_agent_names) if target_agent_names else None
    upgraded = 0
    already_clean = 0
    resumed = 0
    cleared_errors = 0
    retried_lifecycle = 0

    for agent in agents:
        agent_id = str(agent["id"])
        name = str(agent.get("name") or agent_id)
        agent_target_adapter = (
            target_adapter if (target_name_set is None or name in target_name_set) else None
        )
        effective_target_model = (
            _resolve_antigravity_model_for_agent(name, target_model)
            if agent_target_adapter == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE
            else target_model
        )
        if _agent_needs_adapter_upgrade(
            agent,
            workspace_dir,
            target_adapter=agent_target_adapter,
            target_model=effective_target_model,
        ):
            preserved = _preserved_adapter_fields(agent.get("adapterConfig"))
            if agent_target_adapter == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE:
                next_cfg: dict[str, Any] = {
                    "cwd": str(workspace_dir),
                    "model": effective_target_model or DEFAULT_ANTIGRAVITY_MODEL,
                    "effort": "high",
                    "mode": "auto",
                    "timeoutSec": 180,
                    **preserved,
                }
                client.patch(
                    f"/api/agents/{agent_id}",
                    {
                        "adapterType": DEFAULT_ANTIGRAVITY_ADAPTER_TYPE,
                        "adapterConfig": next_cfg,
                        "replaceAdapterConfig": True,
                    },
                )
                upgraded += 1
                log.info(
                    "upgraded_agent_adapter name=%s id=%s -> antigravity_local(model=%s)",
                    name,
                    agent_id,
                    next_cfg["model"],
                )
            else:
                next_cfg = {"cwd": str(workspace_dir), **preserved}
                if target_model and agent_target_adapter == "claude_local":
                    next_cfg["model"] = target_model
                client.patch(
                    f"/api/agents/{agent_id}",
                    {
                        "adapterType": "claude_local",
                        "runner": "paperclip",
                        "adapterConfig": next_cfg,
                        "replaceAdapterConfig": True,
                    },
                )
                upgraded += 1
                log.info(
                    "upgraded_agent_adapter name=%s id=%s -> claude_local(runner=paperclip)",
                    name,
                    agent_id,
                )
        else:
            already_clean += 1

    # Poll until lifecycle verification finishes for all agents, then clear/resume if needed.
    deadline = time.monotonic() + verify_timeout_sec
    final_agents = _list_active_agents(client, company_id)
    retried_once: set[str] = set()
    while time.monotonic() < deadline:
        pending: list[dict[str, Any]] = []
        for agent in final_agents:
            agent_id = str(agent["id"])
            name = str(agent.get("name") or agent_id)
            status = agent.get("status")
            lc_state = agent.get("lifecycleState")
            lc_err = agent.get("lifecycleError")
            if status == "error" or agent.get("errorReason"):
                client.post(f"/api/agents/{agent_id}/clear-error", {})
                cleared_errors += 1
                log.info("cleared_agent_error name=%s id=%s", name, agent_id)
            if lc_err and agent_id not in retried_once:
                client.post(f"/api/agents/{agent_id}/lifecycle/retry", {})
                retried_once.add(agent_id)
                retried_lifecycle += 1
                log.info("retried_agent_lifecycle name=%s id=%s", name, agent_id)
            if status == "paused" and lc_state == "ready":
                client.post(f"/api/agents/{agent_id}/resume", {})
                resumed += 1
                log.info("resumed_agent name=%s id=%s", name, agent_id)
            if status != "idle" or lc_state != "ready" or lc_err:
                pending.append(agent)
        if not pending:
            break
        time.sleep(0.5)
        final_agents = _list_active_agents(client, company_id)

    not_ready = [
        {
            "id": a.get("id"),
            "name": a.get("name"),
            "status": a.get("status"),
            "lifecycleState": a.get("lifecycleState"),
            "lifecycleError": a.get("lifecycleError"),
            "adapterType": a.get("adapterType"),
            "provider": (a.get("adapterConfig") or {}).get("provider"),
            "acpxAgent": (a.get("adapterConfig") or {}).get("acpxAgent"),
        }
        for a in final_agents
        if a.get("status") != "idle"
        or a.get("lifecycleState") != "ready"
        or a.get("lifecycleError")
        or _agent_needs_adapter_upgrade(
            a,
            workspace_dir,
            target_adapter=(
                target_adapter
                if (target_name_set is None or str(a.get("name") or "") in target_name_set)
                else None
            ),
            target_model=(
                _resolve_antigravity_model_for_agent(str(a.get("name") or ""), target_model)
                if (
                    target_adapter == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE
                    and (target_name_set is None or str(a.get("name") or "") in target_name_set)
                )
                else target_model
            ),
        )
    ]
    if not_ready:
        raise PaperclipWireError(
            f"{len(not_ready)} agent(s) failed to reach ready/idle state: "
            f"{json.dumps(not_ready, ensure_ascii=False)}"
        )

    adapter_counts: dict[str, int] = {}
    for a in final_agents:
        atype = str(a.get("adapterType") or "unknown")
        adapter_counts[atype] = adapter_counts.get(atype, 0) + 1

    return {
        "total": len(final_agents),
        "upgraded_adapter": upgraded,
        "already_clean_adapter": already_clean,
        "resumed": resumed,
        "cleared_errors": cleared_errors,
        "retried_lifecycle": retried_lifecycle,
        "idle_ready_count": len(final_agents),
        "adapter_types": sorted(adapter_counts.keys()),
        "adapter_counts": adapter_counts,
        "runtime_harness": target_adapter or "mixed/preserved",
    }


def _ensure_skills(
    client: PaperclipClient,
    company_id: str,
    skill_specs: tuple[RwbSkillSpec, ...] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    started_at = time.monotonic()
    specs = skill_specs if skill_specs is not None else build_all_rwb_skill_specs()

    existing_raw = client.get(f"/api/companies/{company_id}/skills")
    if not isinstance(existing_raw, list):
        raise PaperclipWireError("GET /api/companies/:companyId/skills did not return a list")
    by_slug: dict[str, dict[str, Any]] = {
        str(item["slug"]): item
        for item in existing_raw
        if isinstance(item, dict) and isinstance(item.get("slug"), str)
    }

    existing_ids_to_check = [
        str(by_slug[spec.slug]["id"])
        for spec in specs
        if spec.slug in by_slug and by_slug[spec.slug].get("id")
    ]
    current_markdown_by_id = client.batch_get_skill_files(company_id, existing_ids_to_check)

    skills_by_slug: dict[str, dict[str, Any]] = {}
    created = 0
    updated = 0
    unchanged = 0
    group_counts: dict[str, int] = {}

    for spec in specs:
        group_counts[spec.institute_group] = group_counts.get(spec.institute_group, 0) + 1
        desired_markdown = spec.render_markdown()
        existing = by_slug.get(spec.slug)
        if existing is None:
            created_skill = client.post(
                f"/api/companies/{company_id}/skills",
                {
                    "name": spec.name,
                    "slug": spec.slug,
                    "description": spec.description,
                    "tagline": spec.tagline,
                    "authorName": "Research Workbench (RWB)",
                    "categories": list(spec.categories),
                    "sharingScope": "company",
                    "markdown": desired_markdown,
                },
            )
            if not isinstance(created_skill, dict) or not created_skill.get("id"):
                raise PaperclipWireError(
                    f"Unexpected create skill response for {spec.slug}: {created_skill!r}"
                )
            skills_by_slug[spec.slug] = created_skill
            created += 1
            log.info(
                "created_skill slug=%s group=%s id=%s",
                spec.slug,
                spec.institute_group,
                created_skill["id"],
            )
            continue

        skill_id = str(existing["id"])
        meta_changed = (
            existing.get("description") != spec.description
            or existing.get("tagline") != spec.tagline
            or existing.get("authorName") != "Research Workbench (RWB)"
            or sorted(existing.get("categories") or []) != sorted(spec.categories)
            or existing.get("sharingScope") != "company"
        )
        current_md = current_markdown_by_id.get(skill_id)
        file_changed = current_md != desired_markdown

        if not meta_changed and not file_changed:
            unchanged += 1
            skills_by_slug[spec.slug] = existing
            continue

        # Update SKILL.md first because Paperclip's file update re-derives store metadata
        # (tagline/categories/authorName) from frontmatter; apply metadata PATCH afterwards.
        if file_changed:
            client.patch(
                f"/api/companies/{company_id}/skills/{skill_id}/files",
                {
                    "path": "SKILL.md",
                    "content": desired_markdown,
                },
            )
        if meta_changed or file_changed:
            existing = client.patch(
                f"/api/companies/{company_id}/skills/{skill_id}",
                {
                    "description": spec.description,
                    "tagline": spec.tagline,
                    "authorName": "Research Workbench (RWB)",
                    "categories": list(spec.categories),
                    "sharingScope": "company",
                },
            )
        updated += 1
        log.info(
            "updated_skill slug=%s id=%s file_changed=%s meta_changed=%s",
            spec.slug,
            skill_id,
            file_changed,
            meta_changed,
        )
        skills_by_slug[spec.slug] = existing

    elapsed_sec = round(time.monotonic() - started_at, 3)
    core_total = sum(1 for spec in specs if spec.source_kind == "rwb_core")
    catalog_total = sum(1 for spec in specs if spec.source_kind == "rwb_catalog")
    log.info(
        "skills_ensured total=%d core=%d catalog=%d created=%d updated=%d unchanged=%d elapsed=%.3fs",
        len(skills_by_slug),
        core_total,
        catalog_total,
        created,
        updated,
        unchanged,
        elapsed_sec,
    )
    return skills_by_slug, {
        "total": len(skills_by_slug),
        "core_total": core_total,
        "catalog_total": catalog_total,
        "created": created,
        "updated": updated,
        "unchanged": unchanged,
        "reused": unchanged,
        "elapsed_sec": elapsed_sec,
        "group_counts": group_counts,
        "slugs": [spec.slug for spec in specs],
    }


def _sync_agent_skills(
    client: PaperclipClient,
    company_id: str,
    skills_by_slug: dict[str, dict[str, Any]],
    skill_specs: tuple[RwbSkillSpec, ...] | None = None,
) -> dict[str, Any]:
    specs = skill_specs if skill_specs is not None else build_all_rwb_skill_specs()
    agents = _list_active_agents(client, company_id)
    by_name = {str(a.get("name")): a for a in agents if isinstance(a.get("name"), str)}

    all_rwb_keys: set[str] = set()
    desired_by_agent_name: dict[str, list[str]] = {name: [] for name in by_name}
    core_count_by_agent: dict[str, int] = {name: 0 for name in by_name}
    catalog_count_by_agent: dict[str, int] = {name: 0 for name in by_name}
    for spec in specs:
        skill = skills_by_slug.get(spec.slug)
        if not skill or not skill.get("key"):
            raise PaperclipWireError(f"Missing skill key for slug={spec.slug}")
        skill_key = str(skill["key"])
        all_rwb_keys.add(skill_key)
        for agent_name in spec.target_agents:
            if agent_name not in desired_by_agent_name:
                raise PaperclipWireError(
                    f"Target agent {agent_name!r} for skill {spec.slug!r} not found in company"
                )
            if skill_key not in desired_by_agent_name[agent_name]:
                desired_by_agent_name[agent_name].append(skill_key)
                if spec.source_kind == "rwb_core":
                    core_count_by_agent[agent_name] += 1
                else:
                    catalog_count_by_agent[agent_name] += 1

    synced_agents = 0
    already_synced_agents = 0
    per_agent_rwb_counts: dict[str, int] = {}
    per_agent_total_counts: dict[str, int] = {}
    per_agent_builtin_counts: dict[str, int] = {}
    per_agent_breakdown: dict[str, dict[str, int]] = {}

    for agent_name, rwb_keys in desired_by_agent_name.items():
        agent = by_name[agent_name]
        agent_id = str(agent["id"])
        cfg = agent.get("adapterConfig") if isinstance(agent.get("adapterConfig"), dict) else {}
        skill_sync = (
            cfg.get("paperclipSkillSync") if isinstance(cfg.get("paperclipSkillSync"), dict) else {}
        )
        current_desired = [
            str(entry["key"]) if isinstance(entry, dict) else str(entry)
            for entry in (skill_sync.get("desiredSkills") or [])
        ]
        # Preserve Paperclip built-in skills (e.g. paperclip-* / para-memory-files)
        # and any non-RWB skills already attached to the agent.
        preserved_non_rwb = list(
            dict.fromkeys(key for key in current_desired if key not in all_rwb_keys)
        )
        target_keys = list(dict.fromkeys([*preserved_non_rwb, *rwb_keys]))

        current_unique = set(current_desired)
        needs_sync = current_unique != set(target_keys) or len(current_desired) != len(target_keys)
        if needs_sync:
            client.post(
                f"/api/agents/{agent_id}/skills/sync",
                {
                    "mode": "replace",
                    "desiredSkills": target_keys,
                },
            )
            synced_agents += 1
            added_count = len(set(target_keys) - current_unique)
            removed_count = len(current_unique - set(target_keys))
            log.info(
                "synced_agent_skills name=%s total=%d added=%d removed=%d preserved_builtin=%d",
                agent_name,
                len(target_keys),
                added_count,
                removed_count,
                len(preserved_non_rwb),
            )
        else:
            already_synced_agents += 1

        per_agent_rwb_counts[agent_name] = len(rwb_keys)
        per_agent_builtin_counts[agent_name] = len(preserved_non_rwb)
        per_agent_total_counts[agent_name] = len(target_keys)
        per_agent_breakdown[agent_name] = {
            "total": len(target_keys),
            "rwb_total": len(rwb_keys),
            "rwb_core": core_count_by_agent[agent_name],
            "rwb_catalog": catalog_count_by_agent[agent_name],
            "paperclip_builtin": len(preserved_non_rwb),
        }

    # Read back company skills to report authoritative attachedAgentCount from Paperclip.
    refreshed_skills = client.get(f"/api/companies/{company_id}/skills")
    attached_counts: dict[str, int] = {}
    if isinstance(refreshed_skills, list):
        for item in refreshed_skills:
            if isinstance(item, dict) and item.get("slug") in skills_by_slug:
                attached_counts[str(item["slug"])] = int(item.get("attachedAgentCount") or 0)

    return {
        "agents_synced": synced_agents,
        "agents_already_synced": already_synced_agents,
        "attached_agent_counts": attached_counts,
        "per_agent_rwb_skill_counts": per_agent_rwb_counts,
        "per_agent_builtin_skill_counts": per_agent_builtin_counts,
        "per_agent_total_skill_counts": per_agent_total_counts,
        "per_agent_breakdown": per_agent_breakdown,
    }


def _read_local_mcp_token(token_file: Path) -> str | None:
    if not token_file.is_file():
        repo_root = Path(__file__).resolve().parents[1]
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        try:
            from app.research_web.paperclip_embed.rwb_mcp import ensure_mcp_bearer_token

            return ensure_mcp_bearer_token(token_file)
        except Exception as exc:  # noqa: BLE001 - optional bootstrap fallback
            log.warning("mcp_token_bootstrap_skipped path=%s err=%s", token_file, exc)
            return None
    try:
        token = token_file.read_text(encoding="utf-8").strip()
        return token if token else None
    except OSError as exc:
        log.warning("mcp_token_read_failed path=%s err=%s", token_file, exc)
        return None


def _ensure_mcp_secret(
    client: PaperclipClient,
    company_id: str,
    *,
    secret_name: str,
    secret_value: str,
) -> tuple[str, str]:
    existing_raw = client.get(f"/api/companies/{company_id}/secrets")
    if not isinstance(existing_raw, list):
        raise PaperclipWireError("GET /api/companies/:companyId/secrets did not return a list")
    for item in existing_raw:
        if isinstance(item, dict) and item.get("name") == secret_name:
            return str(item["id"]), "reused"

    created = client.post(
        f"/api/companies/{company_id}/secrets",
        {
            "name": secret_name,
            "provider": "local_encrypted",
            "value": secret_value,
            "description": "RWB local read-only MCP Bearer token (127.0.0.1:18088)",
        },
    )
    if not isinstance(created, dict) or not created.get("id"):
        raise PaperclipWireError(f"Failed creating Paperclip secret {secret_name}: {created!r}")
    return str(created["id"]), "created"


def _ensure_mcp_connector(
    client: PaperclipClient,
    company_id: str,
    *,
    mcp_url: str,
    mcp_token: str | None,
) -> dict[str, Any]:
    validated_mcp_url = _validate_loopback_url(mcp_url, label="mcp_url")
    if not mcp_token:
        return {
            "status": "skipped_no_token",
            "mcp_url": validated_mcp_url,
            "reason": "Local rwb-mcp-token not yet generated",
        }

    secret_name = "RWB_RESEARCH_MCP_TOKEN"
    secret_id, secret_action = _ensure_mcp_secret(
        client,
        company_id,
        secret_name=secret_name,
        secret_value=mcp_token,
    )

    app_name = "RWB 投研只读 MCP (WorkDisk / F5 / Pilot)"
    app_key = "rwb-research-mcp"
    conn_name = "rwb-research-mcp-local"

    apps_resp = client.get(f"/api/companies/{company_id}/tools/applications")
    apps = apps_resp.get("applications", []) if isinstance(apps_resp, dict) else []
    app_row = next(
        (
            a
            for a in apps
            if isinstance(a, dict)
            and (a.get("applicationKey") == app_key or a.get("name") == app_name)
        ),
        None,
    )
    if app_row is None:
        app_row = client.post(
            f"/api/companies/{company_id}/tools/applications",
            {
                "applicationKey": app_key,
                "name": app_name,
                "description": (
                    "Research Workbench 本地只读投研 MCP 服务：提供 WorkDisk 数据湖、"
                    "F5 0-Token 确定性 K 线标注与 Pilot A/B 严格 PIT 实证工具。"
                ),
                "type": "mcp_http",
                "status": "active",
            },
        )
        app_action = "created"
    else:
        app_action = "reused"
    application_id = str(app_row["id"])

    conns_resp = client.get(f"/api/companies/{company_id}/tools/connections")
    conns = conns_resp.get("connections", []) if isinstance(conns_resp, dict) else []
    conn_row = next(
        (
            c
            for c in conns
            if isinstance(c, dict)
            and (c.get("applicationId") == application_id or c.get("name") == conn_name)
        ),
        None,
    )
    desired_transport_config = {
        "serverUrl": validated_mcp_url,
        "url": validated_mcp_url,
        "endpoint": validated_mcp_url,
    }
    desired_cred_refs = [
        {
            "name": "rwb_mcp_bearer",
            "secretId": secret_id,
            "version": "latest",
            "placement": "header",
            "key": "Authorization",
            "prefix": "Bearer ",
        }
    ]
    desired_secret_refs = [
        {
            "secretId": secret_id,
            "versionSelector": "latest",
            "configPath": "headers.Authorization",
            "required": True,
            "label": "RWB Research MCP Bearer Token",
        }
    ]
    if conn_row is None:
        conn_row = client.post(
            f"/api/companies/{company_id}/tools/connections",
            {
                "applicationId": application_id,
                "name": conn_name,
                "connectionPurpose": "tool",
                "transport": "mcp_remote",
                "authKind": "api_key",
                "ownership": "customer",
                "status": "active",
                "enabled": True,
                "config": desired_transport_config,
                "transportConfig": desired_transport_config,
                "credentialRefs": desired_cred_refs,
                "credentialSecretRefs": desired_secret_refs,
            },
        )
        conn_action = "created"
    else:
        conn_action = "reused"
    connection_id = str(conn_row["id"])

    # Install connection for company + all 15 active agents idempotently.
    agents = _list_active_agents(client, company_id)
    desired_installs: list[dict[str, str]] = [{"targetType": "company", "targetId": company_id}]
    for agent in agents:
        desired_installs.append({"targetType": "agent", "targetId": str(agent["id"])})

    existing_installs_resp = client.get(f"/api/tool-connections/{connection_id}/installs")
    existing_installs = (
        existing_installs_resp.get("installs", [])
        if isinstance(existing_installs_resp, dict)
        else []
    )
    existing_pairs = {
        (str(item.get("targetType")), str(item.get("targetId")))
        for item in existing_installs
        if isinstance(item, dict)
    }
    desired_pairs = {(item["targetType"], item["targetId"]) for item in desired_installs}
    if existing_pairs != desired_pairs:
        client.put(
            f"/api/tool-connections/{connection_id}/installs",
            {"installs": desired_installs},
        )
        installs_action = "updated"
    else:
        installs_action = "reused"

    # Refresh MCP catalog and run live health check via Paperclip native endpoints.
    catalog_tools_count = 0
    catalog_status = "not_refreshed"
    try:
        catalog_resp = client.post(f"/api/tool-connections/{connection_id}/catalog/refresh", {})
        if isinstance(catalog_resp, dict):
            entries = (
                catalog_resp.get("entries")
                or catalog_resp.get("catalog")
                or catalog_resp.get("tools")
                or []
            )
            catalog_tools_count = len(entries) if isinstance(entries, list) else 0
        elif isinstance(catalog_resp, list):
            catalog_tools_count = len(catalog_resp)
        catalog_status = "refreshed"
    except PaperclipWireError as exc:
        catalog_status = f"refresh_failed: {exc}"
        log.warning("mcp_catalog_refresh_failed conn=%s err=%s", connection_id, exc)

    health_status = "unchecked"
    try:
        health_resp = client.post(f"/api/tool-connections/{connection_id}/health-check", {})
        if isinstance(health_resp, dict):
            health_status = str(
                health_resp.get("healthStatus")
                or health_resp.get("status")
                or health_resp.get("health")
                or "ok"
            )
        else:
            health_status = "ok"
    except PaperclipWireError as exc:
        health_status = f"health_check_failed: {exc}"
        log.warning("mcp_health_check_failed conn=%s err=%s", connection_id, exc)

    return {
        "status": "registered",
        "mcp_url": validated_mcp_url,
        "secret_name": secret_name,
        "secret_action": secret_action,
        "application_id": application_id,
        "application_action": app_action,
        "connection_id": connection_id,
        "connection_action": conn_action,
        "installs_action": installs_action,
        "installed_targets": len(desired_installs),
        "catalog_status": catalog_status,
        "catalog_tools_count": catalog_tools_count,
        "health_status": health_status,
    }


def wire_rwb_to_paperclip(
    *,
    base_url: str = DEFAULT_PAPERCLIP_URL,
    company_id: str | None = None,
    workspace_dir: Path = DEFAULT_WORKSPACE_DIR,
    mcp_url: str = DEFAULT_MCP_URL,
    mcp_token_file: Path = DEFAULT_MCP_TOKEN_FILE,
    skip_mcp_connector: bool = False,
    adapter: str | None = None,
    model: str | None = None,
    agent_names: tuple[str, ...] | None = None,
    adapter_dir: Path = DEFAULT_ANTIGRAVITY_ADAPTER_DIR,
    skip_antigravity_adapter: bool = False,
) -> dict[str, Any]:
    client = PaperclipClient(base_url)
    health = client.get("/api/health")
    if not isinstance(health, dict) or health.get("status") != "ok":
        raise PaperclipWireError(f"Paperclip health check failed at {client.base_url}: {health!r}")

    company = _resolve_company(client, company_id=company_id)
    resolved_company_id = str(company["id"])

    mcp_token = None if skip_mcp_connector else _read_local_mcp_token(mcp_token_file)

    workspace_result = _provision_workspace(
        workspace_dir,
        mcp_url=mcp_url if not skip_mcp_connector else None,
        mcp_token=mcp_token,
    )
    resolved_workspace = Path(workspace_result["path"])

    antigravity_adapter_result: dict[str, Any]
    antigravity_env_test: dict[str, Any] | None = None
    if skip_antigravity_adapter:
        antigravity_adapter_result = {"status": "skipped_by_flag"}
    else:
        antigravity_adapter_result = _ensure_antigravity_adapter(client, adapter_dir=adapter_dir)
        antigravity_env_test = _verify_adapter_env(
            client,
            resolved_company_id,
            DEFAULT_ANTIGRAVITY_ADAPTER_TYPE,
            resolved_workspace,
            model=(
                model if adapter == DEFAULT_ANTIGRAVITY_ADAPTER_TYPE else DEFAULT_ANTIGRAVITY_MODEL
            ),
        )

    env_test = _verify_claude_local_env(client, resolved_company_id, resolved_workspace)
    agents_result = _upgrade_and_resume_agents(
        client,
        resolved_company_id,
        resolved_workspace,
        target_adapter=adapter,
        target_model=model,
        target_agent_names=agent_names,
    )
    all_skill_specs = build_all_rwb_skill_specs()
    skills_by_slug, skills_result = _ensure_skills(
        client,
        resolved_company_id,
        skill_specs=all_skill_specs,
    )
    skill_sync_result = _sync_agent_skills(
        client,
        resolved_company_id,
        skills_by_slug,
        skill_specs=all_skill_specs,
    )

    if skip_mcp_connector:
        connector_result: dict[str, Any] = {"status": "skipped_by_flag"}
    else:
        connector_result = _ensure_mcp_connector(
            client,
            resolved_company_id,
            mcp_url=mcp_url,
            mcp_token=mcp_token,
        )

    return {
        "ok": True,
        "base_url": client.base_url,
        "company_id": resolved_company_id,
        "company_name": company.get("name"),
        "issue_prefix": company.get("issuePrefix"),
        "workspace": workspace_result,
        "antigravity_adapter": antigravity_adapter_result,
        "antigravity_env_test": (
            {
                "status": antigravity_env_test.get("status"),
                "adapterType": antigravity_env_test.get("adapterType"),
                "checks": antigravity_env_test.get("checks", []),
            }
            if antigravity_env_test
            else None
        ),
        "claude_local_env_test": {
            "status": env_test.get("status"),
            "adapterType": env_test.get("adapterType"),
            "checks": env_test.get("checks", []),
        },
        "agents": agents_result,
        "skills": skills_result,
        "skill_sync": skill_sync_result,
        "mcp_connector": connector_result,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Idempotently wire RWB research skills, claude_local / antigravity_local adapters, "
            "and MCP into Paperclip 8090."
        )
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_PAPERCLIP_URL,
        help=f"Loopback Paperclip base URL (default: {DEFAULT_PAPERCLIP_URL})",
    )
    parser.add_argument(
        "--company-id",
        default=None,
        help="Optional explicit Paperclip company UUID (defaults to issuePrefix=RWB)",
    )
    parser.add_argument(
        "--workspace-dir",
        type=Path,
        default=DEFAULT_WORKSPACE_DIR,
        help=f"Isolated read-only workspace directory (default: {DEFAULT_WORKSPACE_DIR})",
    )
    parser.add_argument(
        "--mcp-url",
        default=DEFAULT_MCP_URL,
        help=f"Loopback RWB MCP endpoint URL (default: {DEFAULT_MCP_URL})",
    )
    parser.add_argument(
        "--mcp-token-file",
        type=Path,
        default=DEFAULT_MCP_TOKEN_FILE,
        help=f"Path to local RWB MCP Bearer token file (default: {DEFAULT_MCP_TOKEN_FILE})",
    )
    parser.add_argument(
        "--skip-mcp-connector",
        action="store_true",
        help="Skip Paperclip MCP connector and .mcp.json wiring (Phase A only)",
    )
    parser.add_argument(
        "--adapter",
        choices=SUPPORTED_CLI_ADAPTERS,
        default=None,
        help=(
            "Optional target runtime adapter to apply to all active agents (or --agent-name subset): "
            "claude_local or antigravity_local. Omit to preserve existing clean adapters."
        ),
    )
    parser.add_argument(
        "--model",
        default=None,
        help=(
            "Optional model override when switching adapters "
            f"(default for antigravity_local: {DEFAULT_ANTIGRAVITY_MODEL})"
        ),
    )
    parser.add_argument(
        "--agent-name",
        action="append",
        dest="agent_names",
        default=None,
        help="Optional repeatable agent name filter when using --adapter (e.g. --agent-name 投委会总编)",
    )
    parser.add_argument(
        "--adapter-dir",
        type=Path,
        default=DEFAULT_ANTIGRAVITY_ADAPTER_DIR,
        help=f"Local path to Antigravity external adapter plugin (default: {DEFAULT_ANTIGRAVITY_ADAPTER_DIR})",
    )
    parser.add_argument(
        "--skip-antigravity-adapter",
        action="store_true",
        help="Skip registering/reloading the external antigravity_local adapter on Paperclip",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    args = _build_parser().parse_args(argv)
    try:
        result = wire_rwb_to_paperclip(
            base_url=args.base_url,
            company_id=args.company_id,
            workspace_dir=args.workspace_dir,
            mcp_url=args.mcp_url,
            mcp_token_file=args.mcp_token_file,
            skip_mcp_connector=args.skip_mcp_connector,
            adapter=args.adapter,
            model=args.model,
            agent_names=tuple(args.agent_names) if args.agent_names else None,
            adapter_dir=args.adapter_dir,
            skip_antigravity_adapter=args.skip_antigravity_adapter,
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(
                f"Wired RWB ({result['company_id']}): "
                f"agents_idle_ready={result['agents']['idle_ready_count']}/{result['agents']['total']}, "
                f"adapters={result['agents'].get('adapter_counts')}, "
                f"skills={result['skills']['total']}, "
                f"mcp={result['mcp_connector'].get('status')}"
            )
        return 0
    except PaperclipWireError as exc:
        log.error("paperclip_wire_error err=%s", exc)
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
