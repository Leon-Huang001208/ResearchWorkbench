# 团队观察池执行与资产笔记

查看时使用 `GET /api/server/team-watchlists`。执行方在实验或报告开始时向 `/api/server/team-watchlists/{pool_id}/runs` 发 POST，提交 `purpose`（`experiment` 或 `report`）和 `execution_id`，携带当前页账号头 `X-RWB-Page-User`。以响应的 `symbols` 为执行输入，保存池号、用途、执行编号、成员版本 `member_version` 和服务器冻结时间 `frozen_at`（Unix 秒）。更换样本另起编号。原地址后追加 `/{purpose}/{execution_id}` 发 GET 复查。缺失或损坏时停止复现，不得回填最新名单。快照成员格式损坏时，读取和重试均返回 503 `watchlist_run_unavailable`，并保留原文件。

网关调用 `watchlist_runs.configure(app, accounts, watchlists_store)`，在通配代理前直接挂载 `watchlist_runs.router`。每个账号库的 `shared` 目录对应唯一团队空间，快照键包含该空间、会话账号、池、用途和执行编号。首次写入以原子链接决定并发胜者，独立执行回执记录完整快照摘要。保留回执时快照缺失将拒绝重建，备份和恢复须同时保留两者。池删除、分组撤权、账号禁用或会话失效阻止历史读取及重试。快照不授予行情、财务、报告或外发权限。执行方仍须单独校验目标资源权限。

`asset_scope.resolve_asset_scope` 使用服务端按账号和时点授权的 DataHub `Resolution`、映射版本及该证券的基金映射。基金集合为空表示已证实非基金，未知时传 `None`。公司经营判断可跨证券，交易判断只属于证券，ETF 持仓只显示关联。`R29-AssetRef-v1` 保存 `scope`、`issuer_id`、`security_id`、`fund_id`、`match_status`、`reference_version`。待匹配没有 ID 和版本。

用户确认后，服务端 `promote_asset_note` 用当前账号的 Store 和 Logic，传入服务端空间、同步授权回调和实时解析器。授权须覆盖当前账号、空间、笔记和提升操作。已有链接时先核冻结引用，再调用 `access_asset_claim` 校验内容和目标，目标缺失拒绝重建。无链接时调用 `create_asset_claim` 处理首次创建和回写丢失，去重依据为账号库、空间和笔记 ID。资产侧 `asset_claim_links` 分空间保存引用，不在旧笔记列表暴露。缺少真实授权映射时保持待匹配。网关直接挂载冻结和重放路由。写入主张前，Logic 必须能按证券代码解析到已存在的实体。资产回写丢失时用原笔记和范围重试，保留主张后续编辑。实验和报告各自负责核验执行权限并消费冻结成员。

提升主张仅可经服务端 `access_asset_claim` 按当前空间、原笔记与实时映射重验后读取或编辑。普通 Logic 页面、统计和派生流程不使用提升主张，撤权和旧绑定缺失均拒绝访问。具体接口及历史派生数据处理见 [Logic 说明](../app/research_web/logic/README.md)。

`multiuser/watchlist_pit.py` 的 `WatchlistPIT` 与 `StockPick` 基于已有团队观察池冻结执行（`freeze=False`）执行服务端个股 PIT 选择与恢复。`select` 校验成员、时区化 `as_of <= frozen_at`、已匹配 `security` 级 `AssetRef`、精确日频未复权 `WarehouseBinding` 与仓库读/导出权限，以首次原子写入（first-writer-wins）持久化 `stock-<identity>.json` 并返回不透明摘要；同一 `execution_id` 下更换标的或漂移时点返回 `409 selection_conflict`。`resume` 仅从原冻结成员与摘要恢复 PIT 完整数据，严禁回退到最新或部分行；池撤权、执行撤权、映射变更、数据集或作用域漂移及读中撤权均 fail-closed 拒绝。
