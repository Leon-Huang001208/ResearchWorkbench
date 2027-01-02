知道接口路径或字段名时，可以直接搜索，例如 `GET /api/research/data/catalog`。按任务查找时，先在下方选业务域，再打开对应操作，核对 HTTP 方法、路径、鉴权、参数、默认值和已登记的响应。

## 数据与研究

- [DataHub 与交接](../../../outputs/research-web-architecture/reference-api-datahub.html)
- [资产观察](../../../outputs/research-web-architecture/reference-api-assets.html)
- [研究会话与 Runtime](../../../outputs/research-web-architecture/reference-api-sessions.html)
- [研究资料与证据](../../../outputs/research-web-architecture/reference-api-knowledge.html)
- [事件与日历研究](../../../outputs/research-web-architecture/reference-api-events.html)
- [研究框架](../../../outputs/research-web-architecture/reference-api-frameworks.html)
- [策略验证](../../../outputs/research-web-architecture/reference-api-strategy.html)

## 方法、自动化与文件

- [能力中心](../../../outputs/research-web-architecture/reference-api-capabilities.html)
- [报告 Workflow](../../../outputs/research-web-architecture/reference-api-report-workflows.html)
- [自动化](../../../outputs/research-web-architecture/reference-api-automation.html)
- [历史报告兼容](../../../outputs/research-web-architecture/reference-api-legacy-reports.html)

## 接入与其他领域

- [MCP Registry](../../../outputs/research-web-architecture/reference-api-mcp.html)
- [本机集成](../../../outputs/research-web-architecture/reference-api-local-integrations.html)
- [集成协调器](../../../outputs/research-web-architecture/reference-api-integrations.html)
- [运行与用量](../../../outputs/research-web-architecture/reference-api-operations.html)
- [AI资讯](../../../outputs/research-web-architecture/reference-api-ai-news.html)
- [热点与事件](../../../outputs/research-web-architecture/reference-api-hot.html)
- [文档读取](../../../outputs/research-web-architecture/reference-api-documentation.html)

## 如何查

先按任务选业务域，再看 Method/Path、鉴权、参数、默认值和响应。全站搜索可直接输入路径或字段名。
技能与数据目录的具体意义，分别由 [Skills（研究技能）](../../../outputs/research-web-architecture/reference-skills.html) 与 [数据字段与口径](../../../outputs/research-web-architecture/reference-data.html) 补充。

## 兼容与覆盖范围

[原单页 API Manual](../../../outputs/research-web-architecture/api-manual.html) 及原操作锚点继续可用；新读者优先使用分域页。
当前覆盖 1035 个操作（含 `local_store` 的 `/api/research/data/local-store/{status,datasets/{dataset_id}/gaps,sync}` 三条路由与 UI Phase 2 新增接口）、1113 个业务参数说明和 9 个已登记命名 `$ref` 2xx 成功响应结构（其余 1026 个操作的响应 schema 尚未登记）。DataHub 业务组已新增 `/api/research/data/tools`、`/api/research/data/tools/{tool_name}`、`/api/research/data/tools/{tool_name}/execute`、`/api/research/data/system/{scope_key}/*` 与 `/api/research/data/local-store/*` 统一入口；原 `/api/research/intel/*` 路由已删除，旧 `/api/research/market/*` 外部取数接口已下线，仅保留 `GET /api/research/market`（只读采集器静默证人）与 `/api/research/market/portfolios*`。
接口返回结构缺口与功能是否可用是不同问题；是否可用还要核对账号和来源条件。
