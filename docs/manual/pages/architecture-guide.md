<a id="从哪个问题开始"></a>

Research Workbench 当前专注于**金融研究数据底座（DataHub）**、**6 大主导航工作区（市场 / 资产 / 情报 / 逻辑 / 策略 / 能力）**与**标准化能力目录**；不再内嵌 FinGPT / Claw 对话工作台，Agent 身份、Skill 编排、插件与模型路由由 **Paperclip** 等外部编排器原生界面统一管理。设置中心采用分组式侧栏与居中单栏卡片布局，「项目文档」已合并至「通用」设置下，「已授权应用」（`/mcp/applications`）归并至账号页与「通用」设置中管理。

从你想理解的流程进入。下面的图分别说明研究任务怎样运行、数据和证据怎样交给下一步，以及外部客户端怎样受授权约束。

<a id="系统与流程"></a>

## 从研究会话到交付

- [研究执行序列](../../../outputs/research-web-architecture/03-research-sequence.html)展示从发起请求到任务执行和结果交付。
- [能力选择与执行](../../../outputs/research-web-architecture/05-capability-flow.html)解释方法、工具和执行环境如何配合。
- [任务状态](../../../outputs/research-web-architecture/06-run-state.html)说明怎样区分等待、运行、完成和失败。
- [报告生产](../../../outputs/research-web-architecture/09-report-workflow-sequence.html)展示报告流程的执行和文件交付。

<a id="设计限制"></a>

## 数据与证据如何流转

[数据、文件与证据](../../../outputs/research-web-architecture/04-data-file-flow.html)展示来源、冻结结果与原件如何交接。判断一份结果能否用于研究或回测时，要检查本次来源、实际日期范围和历史时点可得性。字段含义见[数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)。

## MCP 权限如何工作

[入站 MCP 数据流（早期公开取数试点）](../../../outputs/research-web-architecture/15-inbound-mcp.html)展示客户端、账号授权与只读材料之间的关系。要从外部客户端实操，见[连接 MCP 客户端并读取已授权资料](../../../outputs/research-web-architecture/guide-mcp.html)。要查当前账号可以调用的具体工具，先执行 `tools/list`，再查 [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)。

<a id="接口与源码定位"></a>

## 组件、部署与实现

- [产品与系统边界](../../../outputs/research-web-architecture/00-system-overview.html)解释研究执行、资料和数据的分工。
- [运行结构与部署](../../../outputs/research-web-architecture/01-deployment.html)标明主机、网关、后端和数据位置。
- [组件职责与依赖](../../../outputs/research-web-architecture/02-module-dependencies.html)标明各模块怎样调用。
- [接口与源码索引（API Atlas）](../../../outputs/research-web-architecture/api-atlas.html)可查接口声明和实现位置。请求格式和参数见 [HTTP API](../../../outputs/research-web-architecture/reference-api.html)。
- [完整架构阅读页](../../../outputs/research-web-architecture/architecture.html)集中收录架构图与模块说明。

<a id="保留的设计资料"></a>

[DataHub 工具与技能层设计](../../../outputs/research-web-architecture/design-weknora-datahub.html)按目录、选源、股票行情、执行链和日常核验指向相应文档，也提供原 17 节设计记录入口。

## DataHub 查询、资产观察与 MCP

来源绑定声明已实现的能力、数据集和口径。DataHub 根据请求和来源约束构造查询，由任务执行并返回结果及覆盖信息。冻结快照关联来源、实际范围、数据时点和原件证据，供研究下游复用。

资产观察的历史序列、前端 `app/research_web/ui/datahub-client.mjs` 调用与 MCP 十域工具复用统一 DataHub 查询与工具执行链（`/api/research/data/tools*`、`/api/research/data/system/*` 与 `/api/research/data/queries`）。原 `/api/research/intel/*` 与旧 `/api/research/market/*` 取数接口已下线，`GET /api/research/market` 仅作为只读采集器静默证人保留。Web 入口按工作台登录与资源范围授权，MCP 入口按 OAuth 令牌与工具授权校验。客户端分别通过各自入口追踪任务并读取允许的结果。

[数据与证据流](../../../outputs/research-web-architecture/04-data-file-flow.html)与[入站 MCP 数据流（早期公开取数试点）](../../../outputs/research-web-architecture/15-inbound-mcp.html)展示各入口经过的组件。具体参数见[资产观察 HTTP API](../../../outputs/research-web-architecture/reference-api-assets.html)和[MCP 股票 K 线](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-kline.html)。
