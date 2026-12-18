<a id="要完成什么"></a>

使用支持远程 MCP 的客户端连接 RWB，授权后查找一份已批准分享的数据集，再读它的前 10 行。这个流程使用 `rwb.read` 授权读取已冻结的材料。

<a id="前置条件"></a>
<a id="连接步骤"></a>

## 连接并完成授权

1. 请 RWB 管理员确认入站 MCP 已启用、客户端可以访问实例的私网 HTTPS 地址，且应用已登记。如果要读取数据行，还需账号获准访问对应材料。
2. 在客户端填写 RWB 实例的规范 HTTPS 地址，路径为 `/mcp`，用已登记的应用身份完成 OAuth/PKCE 登录。
3. 在同意页核对账号、应用和 `rwb.read` 授权。连接成功后，先在客户端查看当前令牌的工具列表。

要回看或撤销授权，在 RWB 打开已授权应用入口。

<a id="最小工具调用"></a>

## 发现当前授权的工具

下面是客户端的工具调用对象，**不是直接发送到 HTTP 接口的完整协议报文**。认证和 MCP 初始化由客户端处理。

```json
{
  "name": "rwb_capabilities_list",
  "arguments": {}
}
```

<a id="预期结果"></a>

## 列出获准数据集并读取前 10 行

工具返回当前授权可见的能力元数据：scope 为 rwb.read，execution 为 false，并列出 contexts。没有获准材料时 contexts 可以为空。

只取一个返回的 context_id，再查看该范围内的数据集：

```json
{
  "name": "rwb_datasets_list",
  "arguments": {
    "context_id": "<替换为本次返回的 context_id>"
  }
}
```

预期结果包含 context_id 和 items。不要使用别的账号或上次授权的上下文标识，也不要把空列表解释为整个平台没有数据。

从 items 中选择一条获准数据集，将它的 object_id 作为 dataset_id，再读取少量冻结行：

```json
{
  "name": "rwb_dataset_read",
  "arguments": {
    "context_id": "<替换为该条材料的 context_id>",
    "dataset_id": "<替换为该条材料的 object_id>",
    "view": "rows",
    "offset": 0,
    "limit": 10
  }
}
```

预期结果中 items 是本页数据，total 表示冻结结果总量，partial 表示本次响应未覆盖完整结果，不能直接当作是否还有下一页；同时保留原件与行文件的校验信息。
读取的是已冻结结果，不调用供应商取新数据。items 为空时，先判断是否本来没有数据或已到分页末尾。

## 查询已配置的数据源

获得 `rwb.data.configured` 后，可使用 DataHub 业务工具和以下六项控制工具。以当前令牌的 `tools/list` 和账号来源权限为准。

1. 用 `rwb_datahub_catalog` 查可用来源，调用 `rwb_datahub_browse_domains` 浏览业务域。
2. 用 `rwb_datahub_describe_tool` 查看参数，再用 `rwb_datahub_execute_tool` 按名称提交查询。
3. 保存返回的 `id`，用 `rwb_datahub_status` 分页读取结果，或用 `rwb_datahub_cancel` 取消在途查询。

## 常见错误

- 未认证或 scope 不足时，在客户端重新授权。读取冻结资料只需 `rwb.read`。查询已配置的数据源时，已登记的 `rwb-weknora` 须同时申请 `rwb.read` 与 `rwb.data.configured`。旧授权不会自动增权。
- 工具不存在：以当前 tools/list 为准；rwb.read 不会自动获得取数工具。
- 后端未就绪、维护中或忙碌：按原错误处理；不能通过发现工具冷启动任意研究环境。
- 原件校验失败：停止使用该结果，核对原件与来源，不用部分内容绕过校验。
- 返回过大：缩小受支持的分页范围，保留分页和截断信息。

## 相关参考

- [数据工具（DataHub Tools）](../../../outputs/research-web-architecture/reference-datahub-tools.html)
- [入站 MCP 的授权数据流（早期公开取数试点）](../../../outputs/research-web-architecture/15-inbound-mcp.html)
- [数据字段与口径](../../../outputs/research-web-architecture/reference-data.html)
