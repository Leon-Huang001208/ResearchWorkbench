按研究任务查找产品内置研究能力包，再到能力中心核对当前账号能用的版本、所需资料和工具。需要开始使用时，见[把一个研究技能加入草稿](../../../outputs/research-web-architecture/guide-skills.html)。

> **概念消歧（产品能力包 vs 仓库工程技能）**  
> 本页收录的是 Research Workbench **产品内置研究能力包（共 179 项）**：包含 **165 项 `skill`**（其中投资大师 **33** 项、严格 PIT 实证研究所 **17** 项、V2 Track D 原子研究所 **57** 项）、**4 项 `workflow`** 与 **10 项 `method`**，面向研究会话与报告交付。它们**不同于**仓库 `.agents/skills/` 目录下的开发/Agent 工程工作流技能（仅供开发协作工具使用，不进入产品能力中心目录）。
> **接口入口区分**：`GET /api/research/capabilities`（支持 `?kind=skill|workflow|method`）是能力中心全量目录与版本管理 API，文档中心与前端能力页均读取该入口；`GET /api/research/skills` 仅返回当前工作区最近创建的非 AlphaDesk DSH 会话中的技能列表（无对应会话时返回 `{"items": []}`）。

## 内置技能分类

能力中心的「分类」读取已发布版本的类别。「状态 → 当前可用」按当前账号的执行准入筛选。快览显示数据源、模型工具、关联版本和场景入口等使用条件。按类别打开参考页，再用条目链接或全文搜索直达详情。每项列出适用条件、状态徽章、输入字段、使用示例、输出及依赖。

| 分类 | 条目数 |
| --- | --- |
| 资料研究 | |
| 公司 | |
| 行业 | |
| 基金 | |
| 市场 | |
| 因子研究 | |
| 研报与资料 | |
| 事件与政策 | |
| 行业与主题 | |
| 公司与业绩 | |
| 宏观与资产 | |
| 研究框架 | |
| 市场监控 | |
| 组合 | |
| 量化研究 | |
| 投资大师 · 国外 | |
| 投资大师 · 国内 | |
| 研究组合包 | |

本版内置 Skill 共 165 项，其中投资大师 33 项、严格 PIT 实证研究所 17 项、V2 Track D 原子研究所 57 项（31 个申万一级行业周期专员 + 4 项国金 S09–S12 报告 + 12 项 F5 单指标 + 10 项高胜率形态/量化/宏观/资金专题，对外公开 Skill 共 143 项）；加上 4 项研究流程（`workflow`）与 10 项推理方法（`method`），产品内置能力包总计 **179 项**。市场、研究框架和事件与政策类别包含股市分析、个股多维共振、首席投研总控裁决与风格/行业/多因子轮动配置 Skill，可分别用于事件推演、个股核验与配置轮动。

## 研究流程与推理方法

通用步骤模板和推理方法也在能力中心的技能页，可按分类筛选。模型和依赖条件请查看对应能力详情。这两类分别为 Workflow（4 项）和 Method（10 项），独立于上面的 165 项内置 Skill 统计。

| 分类 | 条目数 |
| --- | --- |
| 研究流程 | |
| 推理方法 | |

## 使用条件

根据 `app/research_web/capabilities/models.py::data_preflight` 对内置种子 `required_tools` 与 `data_requirements` 的静态检查，目前共有 **22 项内置 Skill** 处于 `data_contract_missing`（声明了 DataHub 48 工具或历史 `datahub_*` 工具依赖但尚未声明具体 `data_requirements` 契约，数据预检返回 `unverified`）：

1. **4 项通用研究 Skill**：`document-reading`（资料解读）、`company-research`（公司研究）、`market-commentary`（市场解读）、`factor-database-research`（因子库研究）；
2. **1 项研究框架 Skill**：`framework-research`（框架深度验证，从对应框架页面入口显式触发）；
3. **17 项受控计算器 Skill（`RECEIPT_GATED_SKILLS` 除 `chanlun` 外的全部条目）**：`daily-market-brief`、`policy-sentinel`、`event-review`、`etf-flow-monitor`、`earnings-report-monitor`、`earnings-preview-monitor`、`fund-matcher`、`fund-penetration`、`portfolio-overlap`、`portfolio-benchmark-deviation`、`industry-prosperity`、`industry-quadrant-monitor`、`industry-crowding-monitor`、`rate-ma-timing-research`、`equity-risk-premium-timing`、`style-rotation-research`、`platform-breakout`。

> **特别说明（`chanlun` 与其余内置技能）**：`chanlun`（缠论确认分型与笔研究）已完整声明 `market_bars` / `daily_quotes` 数据契约（不属于 `data_contract_missing`），仅在缺少本机或实盘对照回执时按 `RECEIPT_GATED_SKILLS` 保持待核验；所有分类子页均**逐项渲染各自的真实状态徽章**（不再使用误导性的整页停用横幅）。研究组合包（`research-pack-*`）与已声明契约的 `industry-research`、`fund-evaluation` 按当前账号数据探针与场景入口准入。

投资大师 Skill（33 项）含原稿的判断步骤、案例、引语及来源资料，默认交付文字研究。选择前确认当前模型已验证工具调用。执行时通过 `research_run_script` 读取锁定版本的案例，当前事实依据本次获准的资料和来源。

## Skill 的输入与依赖

普通 Skill 在能力中心的技能页选择分类与「当前可用」，打开快览核对版本和准入后，点击「立即使用」加入研究草稿。按条目提供问题、资料或结构化输入，再提交任务。组合包、原件核验和框架深度验证使用条目指定的入口。

每个 Skill 版本说明用途、适用范围、输入参数、所需资料和数据、执行步骤及输出。分类页的输入、工具和默认格式对应内置种子。示例是研究草稿中的任务指令，或对已获准结构化输入的使用说明。自建能力和更新后的发布版本以该版本的快览为准。实际字段定义见 [HTTP API · 能力中心](../../../outputs/research-web-architecture/reference-api-capabilities.html) 的 `DraftInput`、`VersionInput` 等模型。

## 状态与版本

| 状态或字段 | 如何理解 |
| --- | --- |
| draft | 尚未发布的草稿。 |
| invalid | 检查未通过，先查看 checks。 |
| blocked_dependencies | 依赖不足，不能仅靠启用开关视为可执行。 |
| enabled / disabled | 当前发布能力的启用状态。 |
| has_draft | 已发布版本之外还有未发布编辑。 |
| checks / readiness | 分别查看包检查结果和当前使用条件。 |

已发布版本与草稿分开。内置能力可以复制修改，不能把修改过的草稿冒充原内置版本。

## 输出与质量判断

不同技能的默认格式不同：资料解读没有默认文件格式，公司研究的内置种子列出 docx、html、xlsx。
具体实例仍以所选发布版本的 default_formats、用户请求和当前工具能力为准。
CPU 有界计算器只处理声明的输入和字段映射；缺少必要资料时不能生成看似完整的业务结论。

查看输出时至少核对：输入是否对应本次对象与时点、来源是否明确、缺失是否保留、结果文件是否真实可下载。

## 开发与管理入口

编写新技能可从能力中心复制已有技能开始：修改草稿的说明、输入和指令，执行检查，解决依赖后
发布一个版本，再决定是否启用。复制会创建新草稿，不修改原内置技能；发布与启用是明确的写操作。

| 操作 | 现有接口 |
| --- | --- |
| 列表与详情 | GET /capabilities；GET /capabilities/{cid} |
| 创建与编辑草稿 | POST /capabilities；PATCH /capabilities/{cid}/draft |
| 复制、检查与版本发布 | 按对应能力的 copy、check、versions 接口查阅。 |
| 由专用创建会话产物导入 | POST /capabilities/from-artifact |

以上路径均以 /api/research 为前缀。开发者先查真实请求模型、包检查和版本接口；本页不引入新的加载或执行流程。

## 相关指南

- [把一个研究技能加入草稿](../../../outputs/research-web-architecture/guide-skills.html)
- [数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)
- [HTTP API · 能力中心](../../../outputs/research-web-architecture/reference-api-capabilities.html)
