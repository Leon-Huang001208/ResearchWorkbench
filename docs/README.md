# Research Workbench 文档门户

迭代图 08 的内部 CI 拓扑采用独立代码审阅与同哈希自动视觉证据。需要更新业务、部署或其他结构时，按文档门禁完成实际用户审阅。

[研究会话 API 手册](../outputs/research-web-architecture/reference-api-sessions.html)列出项目研究委托的十项操作。查询队列、领取任务和提交成果需要指定的 Harness 授权连接，其余七项操作使用账号会话。

面向使用者的入口为 [RWB 文档中心](../outputs/research-web-architecture/index.html)：
快速开始 → 数据/Skill/MCP 指南 → 分业务域参考。架构图与源码索引独立放在设计栏目；
本目录继续保留专项工程合同和历史验收记录，不作为新用户教程首页。

七个业务域与候选工具的[DataHub工具与技能层设计](../outputs/research-web-architecture/design-weknora-datahub.html)
归入文档中心“架构与设计”，由[17节讨论稿发布快照](manual/design-weknora-datahub.md)生成，保留历史待实现/候选状态；[已提交设计源](plans/2026-11-24-weknora-datahub-skill-layer.md)继续由接口窗口维护。

当前架构图的[视觉包含性合同](research-web-documentation.md#检查内容与核对标记)保留原strict页面规则，并精确识别有完整度量、可读字号与真实滚动验证的Reader纵滚。四视口、图源／HTML／截图哈希、来源证据和实际看图审阅仍分别核对；任意溢出或单一通过布尔值不能放行。资料、模型、CI与部署验收不由图册检查推定完成。

策略模拟的[策略验证](research-web-strategy-validation.md)记录冻结日线导入、配置与逐笔结果的使用合同。

## WeKnora 资料候选

[WeKnora 研究资料与报告证据](research-web-weknora.md)：固定版本、个人身份绑定、批准时点、原件／分块冻结、只读候选盘点和20题检索对照。当前默认关闭；UI上传／重解析零生成仍 BLOCKED，真实服务、迁移和报告链未验收。报告引用实时核验契约见 [报告引用的 Knowledge 实时核验](knowledge-report-citations.md)。

[事件与日历研究](research-web-event-research.md)是本轮候选的总入口，连接[事件时间线](research-web-event-timeline.md)、[固定研究与独立测试](research-web-event-studies.md)、[市场研究评分](research-web-market-scoring.md)和[图14数据流](../outputs/research-web-architecture/14-event-research.html)。文档区分来源覆盖、描述研究、正式准入与实际部署；入口存在不表示1990全覆盖、真实PIT或平台验收已完成。

新增 [入站 MCP 私网只读合同](research-web-mcp-facade.md)及固定 [授权读取图](../outputs/research-web-architecture/15-inbound-mcp.html)：默认关闭，批准材料、独立 OAuth 与存活后端读取；原生宿主和私网部署尚未验收。

[自选股票 CSV 导入](research-web-watchlist-import.md)记录严格文件格式、规范身份、账户边界、同 Host 共享锁/一次保存、幂等及恢复限制；首批仅已获准本地沪深北股票目录。

2026-10-22 插件契约新增固定包/权限/原生能力映射与支持限制；静态API扫描仍需真实CLI网关，再逐一验证其相对router import与include，未挂载保持拒绝。新模块、路由、Python索引与API Atlas已登记；无新任意文档文件入口或图阅读权限。见[插件合同](research-web-plugins.md)。

全市场概览的三页签见[前端说明](research-web-ui.md#全市场概览)，来源完整性见[DataHub合同](research-web-datahub.md#无会话全市场数据)，无会话读取与缓存见[数据流图](../outputs/research-web-architecture/13-market-overview.html)。

[AI资讯自主采编](research-web-ai-news.md)与[零调用模型评测](ai-news-model-evaluation.md)：原引擎、独立库与管理配置；生产切换待真实闭环验收。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](research-web-ai-news.md)。

私网邀请制服务器从[安装说明](research-web-installation.md#私网邀请制多用户macos-native)进入，账号/代理 API、逐用户存储和同 UID 信任边界均复用现有架构章节。该显式 macOS Native 入口拥有独立网关，架构门禁会验证实际 CLI 装配后收录其声明；不能仅将任意未挂载路由加入清单绕过检查。

本页是仓库文档的唯一人工导航入口。项目当前交付面是 Web-only Research Web；旧 FastAPI 后端接口（`app/api/`）和历史实施方案仍可检索，历史桌面壳与 `app/web/` 已于 2026-12-03 整体退役，不会与现役产品并列。

Research Web 当前安装说明区分 Native 与 Docker：两者复用产品数据与研究接口，安装身份、
运行状态和凭据分别管理。Docker 的构建、健康及 Windows 支持状态应以
[一键安装](research-web-installation.md)和对应任务回执的实际证据判断；本页只负责导航。

文档状态由 [`documentation-governance.json`](documentation-governance.json) 管理：`current` 表示现役答案，`generated` 表示机器生成，`historical` 表示历史证据，`package-internal` 表示随能力包维护，`cleanup-candidate` 表示等待人工确认的残留。

## 用户入门

| 文档 | 状态 | 受众 | 权威范围 | 更新触发 |
| --- | --- | --- | --- | --- |
| [根 README](../README.md) | current | 使用者 | 产品定位、安装、启动、导航 | 用户入口或安装行为变化 |
| [Research Web 一键安装](research-web-installation.md) | current | 使用者、运维 | 锁定依赖、Doctor、启动恢复与页面 ready、跨平台安装 | 安装器、依赖或启动健康合同变化 |
| [Research Web UI](research-web-ui.md) | current | 使用者、前端开发 | 页面、交互与 DOM 合同 | 用户流程或 UI 合同变化 |
| [数据源清单](DATA_SOURCES.md) | current | 使用者、Agent | 行情与文本的选源入口、覆盖和核验状态 | 新来源获证或已有来源发生变化 |
| [能力与版本](research-web-capabilities.md) | current | 使用者、能力开发 | Skill、Method、Tool、Workflow | 能力目录或版本规则变化 |
| [金融、经济、量化与 AI 投研个人百科](finance-encyclopedia/README.md) | current | 个人学习与日常投研查阅 | 宏观货币、市场情绪、财务排雷、行业周期、技术筹码、量化与 AI 投研 6 大板块 26 篇 6 段体词条与离线检索站 `finance-encyclopedia/reader.html` | 新增词条、时代逻辑演变账本修订或 RWB 查数入口变更 |

## 当前架构

首次阅读从 [RWB 文档中心](../outputs/research-web-architecture/index.html) 开始。参考手册可查看数据源清单、字段口径和分域接口。系统架构栏目提供 DataHub 专题导览，架构图及模块说明可从「研究请求如何执行」的侧栏进入。

可选Hot子系统从 [Hot当前边界](../outputs/research-web-architecture/11-hot-events.html) 进入；
它的Host/UI、Node/PG与待交接研究分开记录，不把界面或图文门禁当成完整研究验收。

| 文档 | 状态 | 受众 | 权威范围 | 更新触发 |
| --- | --- | --- | --- | --- |
| [系统架构总览](ARCHITECTURE.md) | current | 所有开发者 | 当前系统边界与兼容面 | 顶层边界变化 |
| [Research Web 架构](architecture/research-web/README.md) | current | Research Web 开发者 | 当前产品的唯一详细架构入口 | Research Web 拓扑或合同变化 |
| [Development Map](DEVELOPMENT_MAP.md) | current | 开发者、Agent | 源码区域、文档、测试和更新触发 | 模块所有权变化 |
| [DataHub](research-web-datahub.md) | current | 数据能力开发者 | DataHub 业务能力、Provider 与快照合同 | DataHub 合同或来源变化 |
| [WorkDisk 本地存储](research-web-local-data-store.md) | current | 数据能力与运维开发者 | WorkDisk 本地数据存储、读取优先级与增量同步合同 | 本地存储或同步合同变化 |
| [WorkDisk 容量估算](research-web-storage-estimation.md) | current | 架构与容量规划开发者 | WorkDisk 1y/5y/10y 全量与轻量化容量估算 | 存储容量模型变化 |
| [研究框架](architecture/research-web/08-research-frameworks.md) | current | 框架开发者 | Gold／Dollar 专用合同与共享边界 | 框架生命周期变化 |

## 开发

- [Super Agent 任务生命周期](super-agent/task-lifecycle.md)：同根输入、Chief 计划、产物与独立 QA、原 PR／CI、总结和恢复。
- [Super Agent 三端责任与证据关联](super-agent/unified-integration.md)：Paperclip、GitHub 与飞书的责任、映射及缺项处理。
- [GitHub 来源准入与原 PR 接续](super-agent/github-intake.md)：Issue 输入、来源去重、授权上界与读取故障交接。
- [Super Agent 个人自动化接入](super-agent/README.md)：本人 `/chief` 项目命令、Mac 原生 Codex、按需岗位与独立 QA、原根预算及 RWB 授权交付边界；历史试点证据不替代当前验收。
- [飞书交付证据核对](super-agent/feishu-auto-delivery.md)：任务、输入、候选、原 PR／CI 与结果通知的关联；格式和能力分别核对。
- [Chief 结果核对与原操作恢复](super-agent/chief-daily-result-recovery.md)：找回原结果、确认当前候选与 CI、对账原操作并按实际状态接续。
- [Agent 工作流](AGENT_WORKFLOW.md)：GitHub/master/短期分支、Mac 开发、Windows 验证、worktree、Platform-aware Minimal Acceptance 和交付证据。
- [本地交付快检](delivery-preflight.md) 说明已知失败复查、构建缓存复用与正式验收的边界。
- [最小验收规划兼容入口](../.claude/commands/verify-task.md)：仅把 Claude 命令转交给项目只读规划器；规则真源仍是 `.agents/verification-policy.json`。
- [共享验收内核接入回执](../.ai/reports/2026-09-29-leon-verification-shared-runtime.md)：受管 runtime 版本、兼容验证与未运行外部门。
- [参考入口](REFERENCE.md)：当前 CLI、API Atlas、生成索引与兼容平台参考。
- [文件指南兼容入口](FILE_GUIDE.md)：旧文件级手册的退役说明与替代入口。
- [Research Web 文档门禁](research-web-documentation.md)：架构清单、图文检查和安全 Web 入口。
- [Research Web 双网页开发实时预览](research-web-dev-preview.md)：开发预览版（`127.0.0.1:18088` / `13081`）与正式常驻版（`8088` / `3081`）的并行访问入口、目录/凭据/Keychain/环境变量隔离边界、前端与后端实时重载机制及 `./scripts/dev_preview.sh` 启停维护命令。
- [前端工作流](frontend/FRONTEND_WORKFLOW.md)：历史前端约定兼容参考；现役 Research Web 以 `app/research_web/ui/`、`app/research_web/ui_frontend/` 和其专项文档为准（`app/web/` 已于 2026-12-03 整体退役）。

## 运维

- [Research Web 运行与用量](research-web-operations.md)：只读健康、用量和存储聚合。
- [GitHub Actions 额度治理](actions-budget.md)：免费分钟、冻结状态、macOS 自动门、Windows 真机 dispatch 的 GitHub CI 及独立实机证据边界。
- [备份、恢复与迁移](backup_restore.md)：当前 Research Web 数据目录、迁移和凭据边界。
- [Research Web 文件交付](research-web-delivery.md)：产物格式、校验和交付状态。
- [桌面打包历史（已退役）](desktop_packaging.md)：2026-12-03 Phase 4 已正式退役桌面壳、sidecar 与桌面 CI 的历史说明。

## 参考与生成物

- [数据存储](DATA_STORAGE.md)：旧兼容 PostgreSQL 平台的表、契约和迁移参考，不是 Research Web 前置条件。
- [Python 文件索引](generated/py_file_index.md)：由脚本生成，不得手工编辑。
- `outputs/research-web-architecture/`：由 Archify 图源生成的交互式图和校验回执；首页与 API Atlas 从架构清单确定性生成。
- `.ai/reports/`：每个任务的实现、验证和架构影响凭证，不是现役产品说明。

## 历史

历史材料统一从 [归档索引](archive/README.md) 进入。归档内容用于追溯当时的方案和证据，不得作为当前启动、接口、架构或支持状态的依据。

## 维护规则

1. 同一主题只有一个 `current` 权威文档；其他位置只写受众专属摘要或链接。
2. 当前事实优先来自代码、配置、测试和真实运行证据；日期型验收进入 `.ai/reports/` 或归档。
3. 新增 Markdown 必须被治理清单分类；生成文档只能由对应生成器更新。
4. 用户可见变化才进入 `CHANGELOG.md`；实现过程、任务状态和评审流水不进入现役说明。

平台与运行方式的能力边界及真实证据见 [Research Web 支持矩阵](research-web-platform-support.md)；任务机器验收和交付摘要见 [Agent 工作流](AGENT_WORKFLOW.md)。

API Atlas 采用领域目录与单列表查阅，领域、Method 和关键词联合筛选；筛选统计分别计算唯一 Method + Path 与源码声明，重复声明保留独立行。主题和密度仅为页内状态，源码完整路径保留在链接的可访问名称与提示中，窄屏使用领域选择器；分类 URL 参数及原搜索/分类 DOM 合同保留。无外部资源、接口调试请求或存储依赖。

<!-- 2026-11-30 文档中心同步与深色模式图标修复 -->
2026-11-30 同步 Wind 七域 10 个业务工具、Phase 2 美国官方 FRED 宏观序列与声明式路由说明至文档中心，并将深色模式下左上角品牌图标统一为 `brightness(0) invert(1)` 纯白；未改变页面清单、CSP 或路由结构。

<!-- 2026-11-30 PyTorch 布局优化与七域分章 -->
2026-11-30 优化文档中心左侧栏紧贴视口左边缘并展开 Wind 七域子导航、修复表格代码标识折行，按七域分章补全全部 10 个业务工具的签名、底层数据源、参数与调用示例；页面清单与 CSP 不变。

2026-11-30 侧栏折叠收拢为 PyTorch 单行固定宽度（`scrollbar-gutter: stable`）+ 内联 SVG 箭头，将 MCP 工具参考拆分为总览→业务域→单工具三级子页并在 `DOCUMENT_NAMES` 登记，同时在 `docs/manual/writing-guide.md` 固化编写与持续维护规范；CSP 与目录隔离不变。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：同步 9 域 63 工具 DataHub、10 个免密钥公开源与 `finboard` / `llm_wiki` / `model_updater` / `research_skills` / `framework_evolution` / `quant_audit` 模块演进记录。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
