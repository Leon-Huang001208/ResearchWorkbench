# 资产笔记的范围与身份核验

`POST /api/research/asset-notes` 可选 `scope`，值为 `issuer`、`security` 或 `fund`。`PATCH /api/research/asset-notes/{note_id}` 可以单改正文或范围。省略范围保留原值。旧笔记未选择范围时仍可编辑，提升前需明确选择。范围表达用户意图，客户端不能写入已核验身份、空间、权限或主张 ID。改笔记不会修改已创建的主张。

在租户请求经过网关认证和后端 `tenant_policy.check_request` 后，服务端调用 `asset_identity.promote_note(service, note_id, space_id=..., confirmed=..., can_promote=..., load_snapshot=..., can_read=..., scope_api=asset_scope)`。`service` 为正在服务该账号的 ResearchService。运行时注入账号 UUID 和实际数据目录，主账号也使用运行时指定目录。网关会话不传给租户。服务端必须提供已核验空间，当前账号、空间、笔记及提升操作授权由同步 `can_promote(account, space, note_id)` 重查。权限必须明确返回 True。未登录、单机无租户绑定以及目录错配不支持该入口。

`load_snapshot(account, space, symbol, at)` 返回该时点的可信 `IdentitySnapshot` 或 None。`can_read(account, space, symbol, evidence)` 逐记录核验当前来源和标的权限。仅证券的完整 code 可匹配。发行关系需有授权可见的两端及关系证据。`Product` 仅描述证券本身，明确非基金时 fund_id 为 None。缺分类、冲突、过期或无权限时不能推出发行人或基金，持仓不传播。证券身份在自身证据有效时可独立使用。

依赖 R29-AssetRef-v1 的 `asset_scope` 和 Logic `create_asset_claim`。生产主数据与逐记录授权供给尚未接入，缺证据保持待匹配。禁止用资产搜索、行情权限、名称或代码生成稳定 ID。当前只扩展笔记保存接口，不公开提升路由。
