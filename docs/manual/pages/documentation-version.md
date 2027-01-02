<a id="本版内容"></a>

本页说明参考手册使用的契约版本、收录范围，以及怎样判断某项能力是否已在当前实例开放。

<a id="结构定义的来源"></a>

## HTTP API 的覆盖范围

[HTTP API](../../../outputs/research-web-architecture/reference-api.html)从同一份已发布的 OpenAPI 快照生成。目前收录 1054 个操作（含 3 条 `local_store` 路由与 UI Phase 2 接口）、1121 个业务参数说明和 9 个已登记的命名 `$ref` 2xx 成功响应结构（其余 1045 个操作的响应 schema 尚未登记）。[数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)完整收录 10 个业务域共 48 个工具及 10 个 `rwb_*` MCP 协议配套工具契约；原 `/api/research/intel/*`、旧 `/api/research/market/*` 取数接口与旧版 raw 查询工具已下线。旧版 API Manual 仍可按原地址和接口锚点访问。

<a id="正在开发的接口"></a>

## 以当前账号确认可用能力

- 查可用数据来源时，以当前账号的目录和实际返回的来源状态为准。见[确认当前账号能用哪些数据](../../../outputs/research-web-architecture/guide-data.html)。
- 查可用 MCP 工具时，以当前令牌的 `tools/list` 为准。[数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)记录工具用途、输入、输出、四态可用性与覆盖范围。
- 指南中的资料和查询标识应替换为本次调用返回的标识。[DataHub 工具与技能层设计](../../../outputs/research-web-architecture/design-weknora-datahub.html)会另外记录候选工具和实施状态。

<a id="如何更新"></a>

## 文档如何维护

接口变更时同步更新契约定义，并复核操作步骤、单位、限制和错误处理。参数、默认值和响应结构在 HTTP API 下从同一份契约生成。
