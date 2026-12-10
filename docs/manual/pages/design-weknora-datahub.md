按需要查工具、选来源或理解执行链。本页聚焦当前统一 DataHub（HTTP API、MCP `/mcp`、内部 DSH Agent 与 `./rwb data` CLI 四通道共用七域 52 个 Wind 工具契约）与 `datahub-client.mjs` 前端数据客户端；判断当前实例可用性时，先核对账号授权和来源配置，再看实际工具发现或取数结果。

## 工具目录与技能

- [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)按七个 Wind 业务域（`stock_data` 19、`fund_data` 11、`index_data` 7、`bond_data` 4、`financial_docs` 7、`economic_data` 3、`analytics_data` 1，共 52 个工具）组织，列出已发布工具的输入、返回、四态可用性、HTTP/MCP/DSH/`./rwb data` CLI 调用样例；跨域 MCP 协议配套工具 `rwb_*` 共 7 个（含 4 项只读材料读取与 3 项目录/状态/取消控制）。
- [连接 MCP 并发现已授权工具](../../../outputs/research-web-architecture/guide-mcp.html#发现当前授权的工具)说明如何取得当前令牌可见的目录。
- [Skills（研究技能）](../../../outputs/research-web-architecture/reference-skills.html)和[使用技能](../../../outputs/research-web-architecture/guide-skills.html)说明工作流如何选用工具及需要哪些输入。

## 选源与数据口径

- [数据源清单](../../../outputs/research-web-architecture/reference-data-sources.html)列出行情和文本来源（含 `eastmoney_market`、`global_indices`、`ext_golddata_intel`、`ext_official_schedule` 与待配置商业源）、覆盖边界、访问条件以及清单维护规则。
- [当前账号的数据目录](../../../outputs/research-web-architecture/guide-data.html)用于检查绑定、配置、授权及来源是否可调用。[数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)说明单位、数据时点、PIT、缺失结果与 [WorkDisk 本地化行情仓（local_store）](../../../outputs/research-web-architecture/reference-data.html#workdisk-本地化行情仓local_store与优先读链路)优先读链路。

## 股票 K 线与快照

- [股票工具目录](../../../outputs/research-web-architecture/reference-datahub-tools-stock.html)汇集 K 线、快照、公司档案、财务、股东、公告、风险等 19 个股票工具。
- 查[股票 K 线](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-kline.html)或[股票行情快照](../../../outputs/research-web-architecture/reference-datahub-tools-get-stock-quote.html)的当前参数与返回字段。比较不同来源时同时核对[数据集语义](../../../outputs/research-web-architecture/reference-data.html#数据集语义)。

## 架构与职责

- [DataHub 查询、资产观察与 MCP](../../../outputs/research-web-architecture/architecture-guide.html#datahub-查询资产观察与-mcp)说明来源、查询、任务、快照、前端 `app/research_web/ui/datahub-client.mjs` 及各入口授权的关系。
- 查 [DataHub HTTP API](../../../outputs/research-web-architecture/reference-api-datahub.html)（含 `/api/research/data/tools*` 与 `/api/research/data/system/*` 统一工具执行及系统只读入口）或[资产观察 HTTP API](../../../outputs/research-web-architecture/reference-api-assets.html)的实际接口；旧 `/api/research/intel/*` 与旧 `/api/research/market/*` 取数接口已下线，`GET /api/research/market` 仅作只读采集器静默证人保留。

## 运行与验收

- [安装和日常检查](../../../outputs/research-web-architecture/operations-guide.html#日常检查)及[常见问题排查](../../../outputs/research-web-architecture/troubleshooting.html)用于确认服务、授权、来源和结果。
- [文档版本与覆盖范围](../../../outputs/research-web-architecture/documentation-version.html)说明参考手册包含哪些契约。执行完成和数据覆盖分别依据[查询完成与数据成功](../../../outputs/research-web-architecture/reference-data.html#查询完成与数据成功)核对。

## 历史设计与实施记录

[阅读完整的 17 节设计快照](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/manual/design-weknora-datahub.md)。其中保留早期候选工具、厂商比较、阶段计划、验收记录和当时的部署状态。
