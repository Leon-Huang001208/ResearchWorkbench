查 Research Web 中核心的协议模块边界、授权机制、能力概念与数据产物术语。

## 协议与模块边界

| 术语 | 源码定位与职责边界 |
| --- | --- |
| `mcp_registry` | `app/research_web/mcp_registry/`：只读维护第三方 MCP 市场与目录元数据（ETag、游标与非秘密缓存），**不安装进程**、**不持有运行态**、**不执行工具**。 |
| `mcp_runtime` | `app/research_web/mcp_runtime/`：管理出站第三方 MCP 服务器的本机安装、沙箱化运行、会话级上游审批与工具执行（RWB 作为客户端调用外部 MCP 工具）。 |
| `mcp_facade` | `app/research_web/mcp_facade/`：RWB 作为服务端的**入站 MCP（`/mcp`）协议外壳**，负责 OAuth 2.1/PKCE 鉴权与 `rwb_*` / DataHub 业务工具投影；数据工具契约权威位于 `app/research_web/datahub/`。 |
| DataHub | `app/research_web/datahub/`：统一的数据能力目录（`catalog.py`）、10 域 48 工具契约（`domains.py` / `task_contracts.py`）、声明式选源路由（`broker.py`）与冻结快照执行层，为 HTTP API、入站 MCP、内部 DSH Agent 与 `./rwb data` CLI 四通道提供同一套业务契约。 |
| 上游金融 MCP（`ext_finance_mcp`） | RWB 作为客户端通过 `datahub/providers_finance_mcp.py` 调用的外部商业金融数据源，依赖账号级 Bearer 凭据，未配置时 fail-closed。 |

## 三套授权机制对比

| 授权机制 | 作用对象与控制边界 | 典型载体 / 接口 |
| --- | --- | --- |
| **入站 MCP OAuth** | 约束外部客户端（如 Codex、WeKnora）经 `/mcp` 访问本账号的权限边界：主分级为 `rwb.read`（只读 4 项冻结材料工具）与 `rwb.data.configured`（已登记的 `rwb-weknora` 可在 `rwb.read` 基础上申请，支持 DataHub 业务工具及六项控制工具，即`rwb_datahub_catalog`、`rwb_datahub_browse_domains`、`rwb_datahub_describe_tool`、`rwb_datahub_execute_tool`、`rwb_datahub_status`、`rwb_datahub_cancel`）。旧别名 `rwb.data.query` 仅兼容已有授权的状态查询和取消，不会静默升级为 `rwb.data.configured`。 | `/.well-known/oauth-*`、OAuth 同意页、`AuthorizationStore` |
| **会话上游授权** | 约束单个研究会话内 Agent 对已安装的出站 MCP 工具或批准材料的会话级调用审批，由研究台用户在会话内显式批准或撤销。 | `POST /api/research/sessions/{sid}/mcp-authorizations` |
| **DataHub 数据源凭据与就绪状态** | 约束本账号对各类外部数据供应商（`wind`、`tinysoft`、`ext_finance_mcp`、`mysql`、`openbb` 等）的配置、依赖与调用资格；通过 `callable` / `allowed` 与工具四态可用性（`available` / `credential_required` / `qa_only` / `planned`）反映。 | 设置 → 数据源、`GET /api/research/data/catalog`、系统凭据库 |

## 能力与工具概念消歧

| 术语 | 精确含义（注意代码中的双义区分） |
| --- | --- |
| **Capability** | 代码库中有两处不同语境：（1）**能力中心能力包**：`GET /api/research/capabilities` 管理的 97 项内置包（`skill` / `workflow` / `method`）及用户草稿；（2）**DataHub 抽象数据能力**：`datahub/catalog.py::CAPABILITY_SPECS` 定义的 20 项底层能力（如 `market_bars`、`financials`、`search_news`）。 |
| **Skill / 技能** | 产品内置 **85 项**研究方法包（含 **33 位**投资大师视角），规定任务输入、工具依赖与输出约定；**不同于**仓库 `.agents/skills/` 下的开发/Agent 工程技能。 |
| **Workflow / 工作流** | 能力中心内置 **4 项**有序研究步骤模板（`kind="workflow"`），定义推荐阶段与关联 Skill，模板本身不代表步骤已执行。 |
| **Method / 推理方法** | 能力中心内置 **10 项**结构化推理程序规范（`kind="method"`），由研究过程或策略政策显式绑定，可复制为普通 Skill 草稿。 |
| **Tool / 数据工具** | 对外统一暴露的 **48 项** DataHub 十域业务工具契约（HTTP `/api/research/data/tools/*`、入站 MCP `/mcp`、内部 DSH Agent `runtime/public-data.mjs` 与 `./rwb data` CLI 四通道共用同一契约），以及仅面向入站 MCP 协议的 **10 项** `rwb_*` 配套工具（含 4 项 `rwb.read` 冻结读取与 6 项 `rwb_datahub_*` 控制工具）。 |

## 产物、档案与数据层高频术语

| 术语 | 含义 |
| --- | --- |
| **Manifest** | 数据集的自描述元信息与校验清单，记录实际来源（`provider`）、查询范围（`actual_range`）、字段单位字典、缺失项（`missing`）、限制（`limitations`）及原件 SHA-256。 |
| **Snapshot / 冻结快照** | 一次数据查询完成后固化保存的不可变结果与元数据，供下游研究、复核与 MCP 共享读取；**取得时间（`retrieved_at`）不自动代表满足历史时点可得性（PIT）**。 |
| **PIT** | Point-in-time，历史时点可得性；判断历史研究或回测能否使用某份数据时，须单独核验披露时间与历史修订版本证据。 |
| **Artifact / 产物** | 研究会话或报告交付流水线生成的版本化输出文件（如 DOCX、HTML、XLSX、PDF、图表），受交付清单与哈希校验管理，与上传输入（`inputs/`）分开。 |
| **Dossier / 长期研究档案** | 跨会话持续追踪单一标的或研究主题的持久档案，记录论点、证据链、时间线与预警信号扫描结果（`/api/research/dossiers/*`）。 |
| **Source / 数据源** | 在 `datahub/catalog.py` 与 `external_sources.json` 中登记的原始上游或公开数据来源（如 `eastmoney_market`、`akshare`、`wind`、`tinysoft`、`cls`、`ext_finance_mcp`），由 `ProviderBinding` 映射到具体数据能力。 |
| **System Scope** | `DataHub.query_system`、`./rwb data run` 与 `/api/research/data/system/{scope_key}/*` 使用的系统级只读缓存与隔离快照分区（如 `market`、`intel`、`cli`），与用户个人研究会话隔离。 |
| **Local Store** | `app/research_web/local_store/` 管理的 Mac mini WorkDisk 本地 SQLite 增量行情/基本面/宏观/文本仓库（`/Volumes/WorkDisk/Data/RWB/market-data`），开启 `RWB_LOCAL_DATA_READ_ENABLED=1` 后按本地优先链路读取并执行严格语义与 PIT 门禁。 |

## 如何组合使用

例如，研究一家公司时，可先在 [Skills（研究技能）](../../../outputs/research-web-architecture/reference-skills.html) 中挑选方法与输入约定，再通过 [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html) 发起已获准的数据查询（经 HTTP 或 MCP），在 [数据字段与口径](../../../outputs/research-web-architecture/reference-data.html) 核对单位、缺失与 PIT 限制，并将经批准分享的冻结快照与研究档案交由外部客户端或下游报告流程复用。
