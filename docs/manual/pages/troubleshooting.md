按看到的症状定位问题。涉及查询时，先保留原查询 ID，便于核对状态和实际结果。

## 登录与文档访问

遇到 `401`，点击「返回 Research Web」并重新登录，再打开刚才的文档。需要运行文档中的 HTTP API 示例时，使用 Research Web 主界面的开发者工具。文档页本身使用隔离的网络策略。

## 来源不可用

在 Research Web 打开「设置 → 数据源」（或调用 `GET /api/research/data/catalog`）找到对应来源，检查「DataHub 已适配」「配置齐备」「依赖齐备」「允许调用」和「当前可调用」，再查看最近的健康状态。具体步骤见[确认当前账号能用哪些数据](../../../outputs/research-web-architecture/guide-data.html)。

## 查询超时或一直运行

先用原查询 ID 查看状态。通过 MCP 提交的查询可调用 `rwb_datahub_status`。需要重试同一个 `request_id` 时，必须保留完全相同的输入。需要取消时，操作范围是这条查询。

## 空结果、缺失与部分覆盖

查询显示 `completed` 时，执行流程已经结束。接下来查看数据结果是 `complete` 还是 `partial`，经 MCP 查询时同时检查 `data_success`。用 `actual_range` 核对实际日期范围，从 `missing` 和 `limitations` 查找缺口。报告结果时，保留数值 `0`、空值、空列表和来源未覆盖各自的含义。字段解释见[数据字段与口径](../../../outputs/research-web-architecture/reference-data.html#查询完成与数据成功)。

## 技能不能执行

打开技能快览，先确认版本是否已启用，再查看缺少的输入、来源或模型工具。想修改内置技能时，从复制的草稿开始，检查通过后发布自己的版本。见[把一个研究技能加入草稿](../../../outputs/research-web-architecture/guide-skills.html)。

## CLI 提示 `python_environment_missing`

`./rwb data` 需要项目原生 Python 环境。启动器先查当前检出目录的 `.venv`，在工作树内还可使用主仓库的原生环境。遇到此错误时，先按安装指南核对本机环境。此时请求尚未到达数据源，无需更换供应商或重试授权。

## MCP 工具找不到或无权

如果 `/mcp` 返回 404，请先确认客户端使用已启用入站 MCP 的多用户网关地址。开发预览直接加载 Web 应用，预览页面可用不代表该地址提供 OAuth 和 MCP 路由。

先核对 RWB 实例地址、应用身份与当前授权，再执行 `tools/list`。只有 `rwb.read` 时，先完成已授权资料读取。需要发起新的数据查询时，请管理员核对 `rwb.data.configured` 授权与来源配置；`tools/list` 只反映令牌可见性，查询结果还取决于当前账号的来源权限。见 [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)。

## 搜索没有结果

尝试搜索更具体的任务词，或直接搜索接口路径、字段原名、工具名，例如 `rwb_dataset_read`。接口和工具的收录依据见[文档版本与覆盖范围](../../../outputs/research-web-architecture/documentation-version.html)。
