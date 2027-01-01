# Research Web 接口清单

策略研究（RSI Wave 11）在 `/api/research/research-drafts` 前缀下新增 8 条按会话身份严格隔离的接口（静态路由全部注册在 `/{draft_id}` 之前，避免 `"rsi"` 被误匹配为草稿编号）：`GET/POST /api/research/research-drafts/rsi/forecasts` 与 `POST /api/research/research-drafts/rsi/forecasts/{forecast_id}/settle`（追加式基本面预测与核销，重复核销返回 409）；`GET /api/research/research-drafts/rsi/evolution/summary`、`POST /api/research/research-drafts/rsi/evolution/distill`、`POST /api/research/research-drafts/rsi/evolution/components` 与 `PATCH /api/research/research-drafts/rsi/evolution/components/{component_id}`（L2 资产蒸馏/登记/生命周期流转与只读 L3 进展统计）；以及 100% 只读的 `GET /api/research/research-drafts/{draft_id}/rsi/prelive-readiness`（A03–A20 实盘前门禁与 JSON/Markdown 月度审计包）。

普通会话查询、读取和冻结复核当前同步状态。停用同步返回 `409 knowledge_sync_disabled`，远端资料库撤权返回 `403 knowledge_library_access_revoked`。已停用的文档不能用旧回执读取或冻结，返回 `409 knowledge_document_not_ready`。

`GET` 和 `PUT /api/research/projects/{project_id}/plan?mode=claw` 分别恢复和保存长期项目计划，模式也可取 `fingpt`。首次写入提供 `revision=0`、`goal` 和 `owner`。`GET /api/server/system/retention` 仅向管理员返回汇总，未配置清单时仅复用当前账号有效的配额用量估计，清单与候选容量为 null，缺少估计时返回 503。知识库冻结回执不含当前研究摘录，读取证据与下载原件分别复核授权。

`GET /api/research/analytics/metrics` 按 category、subject、scenario 交集筛选；`GET /api/research/analytics/metrics/{metric_id}?version=...` 按精确版本查询内置契约。`analytics_routes.py` 另暴露 `/api/research/analytics/{splits,compare,series-changes,factors/review,impact,scores/trace,scores/replay,nav-history/drawdown,trials/audit,roe/trace}`，全部写接口须携带 `X-Research-User-Action: ?1` 且不超过 64 KiB。`/api/research/strategy-experiments` 与 `/api/research/strategy-validation` 统一经 `strategy_experiment_access` 复核可信租户主体与撤权状态。`/api/research/report-runs/handoffs` 在可信身份下接收实验预览与幂等草稿。详见[来源核验](../../research-web-report-handoff.md)。

交付中心与报告运行新增 `POST /api/research/delivery-center/{notifications/summary,tracking/status}` 及 `POST /api/research/report-runs/{run_id}/deliveries/{presend-verify,tracking,correction-plan,notifications/summary}`，仅执行发送前 PDF 完整性校验、回执追踪建议、更正影响计划与通知聚合投影，均保持 `dispatched=false` 不触发外发。独立网关新增 `/api/server/team-handoff/projects/{team_id}/{project_id}/{checklist,inventory,pending}` 及单项 `{offer,accept,decline,assignment}` 接口，严格执行团队 RBAC 与私人笔记隔离。DataHub `WarehouseBridge` / `ResearchWarehouse` 读路径接入 `recorded_facts`，在结果元数据 `recorded_facts` 中附带权威修订血缘与版本信息。

主租户经内部 `POST /api/server/internal/report-handoff/check` 认领单次请求并复核原会话，仅允许携带当前实例密钥的本机回环请求。实验交接要求独立的观察池执行 ID 及服务端权威核验。缺少核验返回 403，另存新稿也必须提交稳定请求键。

在[成果交付中心](../../delivery-center.md)，`GET /api/research/delivery-center` 按 `q`、`view=tasks|files` 和 `status=all|draft|final|missing` 筛选当前账号可读的成果。回跳前调用 `GET /api/research/delivery-center/{task_id}` 复核来源。失效、撤权或在受限租户中访问绑定报告均返回 404。两个接口只读，不提供下载地址。

[报告交付登记](../../delivery-versions.md)沿用原方案、执行、历史与局部重试接口。逐目标复核授权、格式、版本和摘要后仅作内部登记。旧记录缺少版本清单时不能重试，原件失效时不替换为新版本。

市场模块新增只读 `GET /api/research/market/lake-anchors`（按 SQLite `mode=ro` 返回本地湖十年国债、汇率、南向净流与两融锚点）与 `POST /api/research/market/brief/push`（要求 `X-Research-User-Action: ?1`，支持 `dry_run` 预览并复用既有 `DeliveryChannelStore` / `DeliveryTransport` 推送盘后速报）。

能力列表与详情的 `readiness.admitted` 包含已发布工作流的步骤工具要求。模型工具能力未验证时，显式发送需要工具的工作流返回 HTTP 409 和 `model_tool_capability_unverified`。

研究服务提供引用读取与绑定、全局和单期更正分析、应用更正五项操作。独立网关另提供 GET `/api/server/system/recovery` 和 `/api/server/system/versions`，不计入研究服务的 OpenAPI 操作数。

`GET /api/server/system/diagnostics` 限网关管理员，仅返回当前账号的只读诊断，响应禁止缓存。快照提供方拒绝业务访问时返回 403 `access_denied`，带系统错误号的文件权限故障及其他 I/O 异常返回 503 `diagnostics_unavailable`。两类错误只返回 `code`，见[快照约定](../../research-web-system-diagnostics.md)。网关同时挂载管理员只读的 `GET /api/server/system/business`（由 `business_snapshot_reader` 聚合服务探针与业务影响摘要）与 `GET /api/server/system/inventory`（由 `inventory_reader` 校验不可变清单发布并输出只读留存预览，未发布或过期返回 503），均受会话与角色前后双检约束且不计入研究服务 OpenAPI。研究服务启动默认装配真实 `DailyHost`、`TeamHandoff`（及 `delivery_plans` R33.3 团队审批延续复核）与 R34 `CorrectionResolver` 证据/封存链。`POST /api/research/knowledge/read` 的 `mode=reuse` 要求 `X-Research-User-Action: ?1`，接受当前会话和 1 至 8 个证据标识。内部数据接口不开放复用。

团队观察池以 `POST /api/server/team-watchlists/{pool_id}/runs` 冻结本次执行成员，以 `GET /api/server/team-watchlists/{pool_id}/runs/{purpose}/{execution_id}` 重读。两者都复核当前账号及分组。见[执行与资产笔记](../../research-web-market-runs.md)。

`/api/research/discovery/candidates` 支持 GET 列表及 POST 采集，POST `/{event_id}/actions` 处理指定版本的分组。逻辑主张在 `/api/research/logic/claims/{claim_id}` 下用 POST `/condition` 检查条件，用 POST `/review` 提交人工决定。写操作要求明确用户动作。


## 个人影响和情报待办

- [网关](../../research-web-system-impact.md)的 `GET /api/server/system/impact` 要求登录会话和唯一匹配的 `X-RWB-Page-User`，响应禁止缓存。仅网关向已运行的个人租户调用 `POST /api/research/internal/system-impact`，校验网关密钥及绑定账号。内部调用不列入公开 OpenAPI。
- [情报待办转主张](../../../app/research_web/logic/discovery-claims.md)使用 `POST /api/research/logic/discovery-claims`，要求 `X-Research-User-Action: ?1`。关联写入失败返回 `503 discovery_claim_link_pending`，用原请求重试。授权失效或归档已变化时须重新核对。

`POST /api/research/analytics/scores/preview` 在当前请求内按指定方法版本计算分项贡献、覆盖率、跨期变化和权重敏感性。需要明确用户动作，最多 64 KiB，不写入正式评分。详见[评分试算](../../research-web-market-scoring.md#analytics-多版本评分试算)。

ETF 回测以窗口首点为基准，`max_drawdown_pct` 返回非正百分数。事件回放使用独立初始资金，`max_drawdown` 返回非负损失比率。两者共用 [Analytics 回撤口径](../../research-web-event-studies.md#analytics-最大回撤-v100)，不增加路由。

`/api/research/project-tasks` 支持 GET 按 session_id 查历史和 POST 新建。POST `/{key}/assign` 分配待领取任务，POST `/{key}/revoke` 撤回授权，POST `/{key}/review` 以 submission_id 核验指定成果，记录 accepted 或 rejected。POST `/{key}/manual-package` 将未分配任务转为人工交接并返回任务材料，POST `/{key}/manual-result` 录入人工成果。个人连接专用 GET `/queue`、POST `/claim` 和 POST `/submit` 均位于同一前缀下。

国金 `get_index_kline` 和 `get_index_quote` 仍要求有效收盘。返回行缺少开、高、低任一项时报告 `partial`、缺失字段及 `index_incomplete_ohlc`。报价只检查最新返回行。

报告编辑器按期次创建和撤销局部改稿任务。作者指定文件摘要、正文对象和连接。Harness 仅能读取分配给当前连接的任务，返回任务 ID 和新正文。写入时服务端在同一把目录锁下核对任务和版本，保存文件并结束任务。操作见[改稿连接](../../research-web-mcp-facade.md#报告局部改稿)。

读取个人自选列表时，条目附带 `pinyin_abbr` 供本地筛选。旧响应缺少该字段时，客户端仍可按名称、代码和别名匹配。

国金 `search_assets` 对带 `.US` 的完整股票代码精确匹配。缺少新鲜全量目录时，`metadata.directories["US.stock"].coverage.scope` 为 `exact`，最多核对 500 行、4 页。超限、错码或分页中断均返回加载失败，合法零行返回 `empty`。

个人自选新增港股股票时，显式带 `.HK` 的非零数字代码补足五位。排序和删除先匹配原键，未找到时才匹配唯一的股票别名。多条旧记录对应同一规范代码时返回 409，请指定原键。

`get_stock_board` 的涨停池按日期查询，不接受 `asset`。`search_announcements` 用东财按股票分页时不接受关键词和日期，知丘公告的证券参数限沪深 A 股。`get_earnings_transcript` 的公开来源只支持 `meeting`，会议日历只按起始日和条数查询。

自选接口仅对 `asset_type=index` 的记录将 `NDX` 和 `US.NDX` 视为 `NDX.GI`。新增时写入完整代码，重复加入返回 409，排序与删除可匹配原有别名。同名非指数保留原代码，排序与删除优先匹配精确代码，操作指数请使用 `NDX.GI`。

内部 `business-query` 的指数成分事后还原示例为 `arguments={"index":"HSCI.HI","view":"retrospective","as_of":"2024-12-09","page":2,"page_size":500}`。请求顶层不复制该日期。

`get_stock_kline` 的国金港股不复权日线沿用 `pre_close` 字段。浏览器按同一证券当日有效前收计算日涨跌，缺失时回退上一根收盘。未增加请求参数或接口。价格显示保留有效第三位，接口继续返回原始数值。

`POST /api/research/data/tools/get_index_constituents/execute` 的 `arguments.view` 新增 `retrospective` 和 `etf_reference`。两种视图都禁止正式回测。

## 本人后端的 PIT 读取

`POST /api/research/internal/pit/read` 只供网关向本人后端发起只读调用，不进入公开 OpenAPI。请求只接受 `user_id`、`name`、`arguments`，账户来自已验证身份。参数须符合对应工具签名，条数参数为 1 至 100 的整数。网关和后端均验证工具与参数，租户后端还验证网关凭据、账户和运行模式。网关只接受含布尔 `available` 的工具结果。旧后端不支持时停止，不把内部调用转为网关直接读库。

## 多用户个股估值

页面启动时从已认证的 `GET /api/server/me` 响应读取顶层 `valuation_session`（64 位小写十六进制字符串），只保留在页面内存中。它由当前网关进程根据会话派生，不能用于登录。网关重启或重新登录后需刷新页面。

两条估值接口均要求当前普通账户与 `X-RWB-Page-User` 一致，并且只携带一个 `X-RWB-Valuation-Session`，取值为原页的 `valuation_session`。登录有效且用户一致时，缺失、重复、伪造或同账户旧会话的标识均返回 `401 session_revoked`。授权由服务端决定。身份和估值响应均设置 `Cache-Control: no-store`。

| 请求 | 输入 | 用户可见结果 |
| --- | --- | --- |
| `GET /api/server/me/valuation/shared` | 查询参数 `symbol` | 只读获准的 `stock_valuation` 记录。按用户、证券、数据日、有效期及字段核对。默认拒绝，无记录或过期均不触发厂商刷新。 |
| `POST /api/server/me/valuation/personal` | JSON 对象含 `symbol` 和 `source`，首期仅 `wind` | 主动使用本人助手和额度，结果随原请求返回。失败不自动再发，重新请求可能再次扣额。 |

隔离试点通过 `create_gateway(valuation_pilot=pilot)` 注入进程内 `ValuationPilot`。`publish` 和 `revoke_shared` 只控制共享记录。旧 `valuation_grants` 只用于共享，不能与试点对象混用。`allow_personal` 绑定用户、个人令牌记录 ID 和带时区的到期时间，`revoke_personal` 撤回该授权。再次授权会建立新实例，旧任务不能恢复。两类授权均不能由网页或助手自行声明。

```mermaid
sequenceDiagram
    participant P as 发起页面
    participant G as 登录网关
    participant B as 本人电脑上的助手
    P->>G: 读取登录身份
    G-->>P: 当前用户和估值会话标识
    P->>G: 读取共享估值
    G->>G: 校验会话与服务端授权范围
    G-->>P: 共享记录或不可用原因
    opt 本人主动查询
        P->>G: 请求个人估值
        G->>G: 检查本人授权、助手版本、设备与频率
        B->>G: 领取本人任务
        G-->>B: 证券、来源和限定字段
        B->>G: 用原连接和任务编号申请执行确认
        G->>G: 复核当前会话、令牌和原授权实例
        G-->>B: 仅允许确认一次，失败即停止
        B->>G: 确认成功后调用本人来源并提交裁剪结果或错误类别
        G->>G: 校验设备令牌、已确认的在途任务与结果
        G-->>B: 返回收讫状态
        G->>G: 交付前复核原会话与试点授权
        G-->>P: 仅向原请求交付或返回错误
    end
```

响应以 `symbol`、`mode`、`source`、`status` 区分记录。`data_date` 表示数据日，未知时保留空值，`collected_at` 表示采集时刻。`fields` 包含 `close`、`pe_ttm`、`pb`、`pb_mrq`、`ps_ttm`、`total_shares`。每列独立报告 `status` 和 `value`，`ok` 可为零，`missing`、`unsupported`、`denied`、`expired` 不能用其他列或来源回填。`pb` 与 `pb_mrq` 分开。

`symbol` 限 `6xxxxx.SH`、`00xxxx.SZ`、`30xxxx.SZ`，其中 `x` 为十进制数字。仅核对格式，不据此认定证券存在。本批共享快照只接受 `synthetic` 测试来源。个人助手使用已连接的 WindPy，读取 `close`、`pe_ttm`、`pb_lf`，`pb_lf` 映射为 `pb`。按列名匹配，支持的列缺失时标为 `missing`，保留其他有效值。重复、未知列或错行会使整笔响应无效。其余三列标为 `unsupported`。本次 WSS 查询没有可核实的交易日，`data_date` 返回 `null`。设备时钟只用于采集时间。

网页个人查询未获授权时返回 `403 permission_denied`。同一用户一次只允许一个个人任务，已有任务时返回 `429 local_data_bridge_busy`。同一网关进程内每用户最近 60 秒最多成功确认 10 次，超限在入队前返回 `429 rate_limited`。确认回包丢失仍计入次数，换设备不重置，进程重启会重置。次数只用于限制新请求，实际费用取决于厂商。

助手使用个人 Bearer 令牌向 `POST /api/server/data-bridge/confirm` 提交 `client_id` 与 `job_id`。仅收到 `200` 且 `ok` 为 `true` 才能执行，不自动重试。失败、迟到或重复确认不能启动新调用。上交时网关校验设备令牌、客户端、已确认的在途任务和结果。向原页面交付前，网关再次核对原会话和试点授权。若确认后仅撤回试点授权，助手可能收到 `200` 收讫，原页面仍会收到 `403`。确认与厂商调用之间仍可能发生撤权，不能保证取消已发出的调用。

个人查询不生成观察编号、下载链接或历史查询接口。会话失效、超时、取消或断开后，助手可能已调用厂商，丢弃结果不等于返还额度。网站临时交付不删除助手本机原有缓存。生产代理检查见[安装说明](../../research-web-installation.md#多用户个股估值试点)。

> **2026-12-18 统一 `rwb` 本地数据桥安装器、清单自更新、天软离线轮子与目录选择接口（v2.6.1）**：在既有 `/api/server/data-bridge/*` 族下维护 9 条接口（均登记于 `architecture-map.json` 且全部 `Cache-Control: no-store`）：`GET /api/server/data-bridge/{manifest,script,cjpy.whl,install.sh,install.ps1}`（Bearer PAT 或已登录会话鉴权，绝不接受 URL 查询串令牌；`manifest` 下发 `latest_version`、`min_supported_version`、`script_sha256`、`deps_fingerprint` 与 `cjpy_wheel_filename` / `cjpy_wheel_sha256` / `cjpy_wheel_url`；`cjpy.whl` 返回仓库内置 `cjpy` wheel 并附 `X-RWB-Cjpy-SHA256` 与 `nosniff`，供安装器与 `rwb update` 校验后 `--no-index --no-deps` 自动离线安装）、`POST /api/server/data-bridge/self-update`（会话鉴权、租户严格隔离，支持单设备或 `all_devices=true` 批量下发 `bridge.self_update`）、`GET/PUT /api/server/data-bridge/preferences`（会话鉴权、零服务端持久化，经用户本人在线桥接读写本机 `cache_max_mb` 与 `reports_dir`）、`POST /api/server/data-bridge/pick-directory`（会话鉴权、CSRF 与 `X-RWB-Page-User` 校验，要求 `v2.6.1+` 客户端，派发 `bridge.prefs.pick_dir` 在用户电脑拉起原生文件夹选择弹窗并拒绝符号链接）；`POST /api/server/data-bridge/poll` 同步支持上报 `disk_free_bytes` 并在 `204/200` 响应头附带 `X-RWB-Bridge-Latest-Version` 与 `X-RWB-Bridge-Min-Version` 协议握手字段。

> **2026-12-14 `PUT /api/research/delivery-channels` 扩展 `feishu_app` 渠道类型**：`DeliveryChannelPut.kind` 新增 `"feishu_app"` 及可选字段 `app_id` / `receive_id` / `receive_id_type`（复用 `secret` 存 `app_secret`，全部落入本机加密凭据库，零明文落盘与回传）；`POST /api/research/delivery-channels/{id}/test` 与定时交付经既有 `PinnedHTTPSTransport` 调用飞书 OpenAPI 单聊发送；公开路由集合不变。

> **2026-12-24 外置 Harness 注册表与 FinGPT 运行/导出/联动接口族（M1–M3）**：在单用户/主管理员边界下直接挂载 5 组子路由（非主租户 fail-closed 返回 `403 external_harness_forbidden`）：(1) `harness_registry/routes.py` 提供 `/api/research/harnesses`、`/{harness_id}`、`/probe`、`/preference`（返回 `legacy_engines_enabled`）；(2) `fingpt_harness/routes.py` 提供 `/api/research/fingpt-harness/{folders,library/knowledge,library/reports,sessions,sessions/search}` 及会话下 `organization`、`harness`、`turns`、`stop`、`steer`、`stream`（`after_seq` 续传）、`events`、`uploads`、`inputs`、`references`、`files`、`notes`；(3) `fingpt_harness/export_routes.py` 提供 `POST /api/research/fingpt-harness/sessions/{sid}/export`（`docx`/`pdf`/`zip`/`md`，`nosniff` + `no-store`）；(4) `fingpt_harness/linkage_routes.py` 提供 `GET /linkages/targets` 与 `save-knowledge`、`send-delivery`、`handoff-report-project`（均要求 `X-Research-User-Action: ?1`）及严格只读的 `automation-prefill`；(5) `fingpt_harness/mcp_bridge.py` 在 `not service_only` 时挂载受控 `GET/POST /mcp/harness`（`include_in_schema=False`，校验短时效 per-turn Bearer Token，缺省或失效返回 `401`）。全部公开路由与参数说明同步登记于 `architecture-map.json` 及 `docs/manual/api-reference.json`。

> **2026-12-25 FinGPT V2-M1 扩展路由**：`fingpt_harness/routes.py` 新增 `GET /api/research/fingpt-harness/skills`（`q` 筛选已启用的投研技能，供输入框 `$` 选择器使用）与 `PATCH /api/research/fingpt-harness/sessions/{sid}/context`（更新 `pinned_skills` 与 `as_of` 研究时点），均沿用主管理员/本机单用户 `403 external_harness_forbidden` 守卫与 `extra="forbid"` 参数校验；`GET /sessions/{sid}` 同步返回有序 `timeline` 与 `mounted_capabilities`。

> **2026-12-25 FinGPT V2-M2 扩展路由**：`fingpt_harness/routes.py` 新增 `POST /api/research/fingpt-harness/sessions/{sid}/resume`（主管理员/单用户 `403` 守卫、`ResumeTurnRequest` `extra="forbid"`，支持同底座或切底座断点续跑并返回单调 `seq` SSE 流）；`POST .../turns` 与 `POST .../steer` 扩展可选 `focus_selection`；`PATCH .../context` 扩展默认关闭的 `notify_on_complete` / `notify_channel_ids`；`GET .../sessions/{sid}` 补充 `todo_progress`、`ai_note_groups`、来源 `query_group`/`institution`/`source_date` 与通知配置。

> **2026-12-25 FinGPT V2-M3 多底座交叉复核与 Agent 协同路由**：`fingpt_harness/routes.py` 新增 `POST /api/research/fingpt-harness/sessions/{sid}/cross-review`（主管理员/单用户 `403 external_harness_forbidden`、`CrossReviewRequest` `extra="forbid"`、三视角 `data_audit`/`red_team`/`comprehensive` 与单调 `seq` SSE 流，追加独立 `turn_kind="cross_review"` 轮次且零篡改原报告）；`POST .../turns` 扩展默认关闭的可选 `collaboration`（`enabled` + 1–2 个已就绪外置 `workers`），流式推送 `collab_plan`、`collab_branch_status`、`collab_synthesis` 及分支归属字段（`collab_branch_id`/`agent_label`/`harness_id`/`model_id`），`/stop` 同步终止主/协作者全部子进程组。

> **2026-12-25 FinGPT V3-M2 单键深度研究与统一 `@` 提及检索路由**：`fingpt_harness/routes.py` 新增 `GET /api/research/fingpt-harness/mentions`（主管理员/单用户 `403 external_harness_forbidden`，参数 `q`/`session_id`/`limit` 均附完整 OpenAPI 说明，返回 `tickers`/`session_files`/`knowledge`/`reports` 四类候选）；`POST /sessions`、`PUT /sessions/{sid}/harness` 与 `POST .../turns` 扩展可选 `deep_research`（兼容旧 `mode`）、`plan_first`（`/plan`）、`referenced_tickers`、`referenced_materials` 与用户消息 `inline_tokens` 持久化，同时放松 `collaboration.enabled=true` 为随时显式可选、并对 `as_of` 实施服务端合法历史日期校验（非法/未来日期返回 `422 invalid_as_of_date`）；会话详情、`GET/PATCH /notes` 与 SSE `snapshot` 投影两级树状 `todo_tree`（镜像至 `todo_progress.tree`）。

> **2026-12-25 FinGPT V3-M4 专业电子表格预览与 `.chart.json` v2 多视图路由**：`fingpt_harness/routes.py` 扩展 `GET /api/research/fingpt-harness/sessions/{sid}/files/{rel_path:path}/preview`（新增 `max_cols` 查询参数并保留 V2 `kind="table"` 兼容）并新增无路径歧义别名 `GET /api/research/fingpt-harness/sessions/{sid}/file-preview`（`path`/`sheet`/`max_rows`/`max_cols` 全附 OpenAPI 说明，主管理员 `403` 与严格路径穿越/符号链接 `403` 守卫），经 `spreadsheet_preview.py` 输出 `.xlsx` 多工作表样式/合并单元格/列宽 `grid` 与 `.csv`/`.tsv` 有界 `raw_text`；`.chart.json` 升级 v2 多视图协议（`views[]`/`default_view`/`reference_lines[]`/`series[].badge`/`data_labels`/`footnote`、上限 2,500 点并同步 `Pillow` 导出）。

> **2026-12-30 FinGPT `/compare` Studio V1/V2 零 LLM 窗口重算路由**：`fingpt_harness/routes.py` 新增 `POST /api/research/fingpt-harness/sessions/{sid}/compare-preview`（主管理员/单用户 `403 external_harness_forbidden`、`ComparePreviewRequest` `extra="forbid"`，接收 2–6 个标的、`window`/`dimensions`/`start_date`/`end_date`/`as_of` 以及 V2 新增的 `benchmark_symbol` 与 `base_symbol`；`CompareOptionsPayload` 同步透传相同可选字段），不触发 LLM 也不落盘写工作区，直接经 `compare_prefetch.prefetch_compare_bundle()` 实时重算 `version: 2` 跨资产多标的对比矩阵（覆盖股票/ETF/基金/指数/大宗商品/期货/外汇分流、财务现金流与估值一致预期、流动性与夏普/卡玛/胜率风险指标、分年度收益拆解、N×N 日收益 Pearson 相关性矩阵、可切换基准标的与大盘基准叠加）及三视图 `.chart.json`（归一化走势含虚线基准曲线 / 收益与回撤 / 相对强弱）。

> **2026-12-14 V3 Wave 2 · Track V3-B 接口不变说明**：仅在 `app/research_web/pit_cockpit_routes.py` 同步 V3 分类衰减阈值（`defensive_shield` vs `equity_offensive`）与双档 Meta-Regime（`right_side_high_beta`/`aggressive` vs `steady_balanced`/`balanced`）只读投影兼容，保持纯标准库 `mode=ro`、零 `research_engine` 导入及既有 `/api/research/pit-cockpit/*` 7 条端点与 OpenAPI 契约完全不变。

> **2026-12-13 Track C Phase C2 接口不变说明**：本轮仅在 `FrameworkService` 增加内部领域方法 `live_charts()` / `refresh_live_charts()`，并在独立子模块扩展 Python API（统一仓适配、四大报告引擎、热文件夹/Bot 摄入、活图表与底稿模板闭环），未新增或修改任何公开 HTTP 路由或 OpenAPI 契约。

> **2026-12-12 多用户治理、告警与团队协同路由（M1–M5 & R2-D1–D5）**：新增批量建号/强退/休眠/治理/删除（`/api/server/users/{batch,{user_id}/force-logout,{user_id}/hibernate,{user_id}/governance,{user_id},mcp-tokens/revoke-all}`）、安全概览与管理员告警（`/api/server/security/{overview,unban-ip,unlock-account,alerts,alerts/test}`）、本机桥接诊断/清缓存与本地只读研报（`/api/server/data-bridge/{diagnose,clear-cache}`、`/api/server/local-reports*`）、团队只读模板/股票池/研报阅览室（`/api/server/{shared-templates*,team-watchlists*,team-reports*}`），以及首登强制改密（`must_change_password`）。均已登记至 `architecture-map.json`。

> **2026-12-11 本机数据源桥接与一键启动包路由**：新增 `POST /api/server/data-bridge/{poll,result,disconnect}`、`GET /api/server/data-bridge/status`、`GET /api/server/data-bridge/client-bundle`（已登录浏览器会话下载含 `rwb_data_bridge.py`、内置 `cjpy` wheel 与 Windows/macOS 双击启动脚本的 `.zip`）及内部租户回调 `GET/POST /api/server/internal/data-bridge/{status,query}`。

> **2026-12-11 Harness MCP 与 Token 管理路由**：新增 `POST/GET /mcp/harness`、`GET/POST/DELETE /api/server/me/mcp-tokens*` 及管理员接口 `/api/server/users/{user_id}/mcp-tokens*`。

> **2026-12-11 多用户登录与建号兼容**：`POST /api/server/login` 支持以 `username` 或绑定 `email`（上限 254 字符）登录同一账号，`POST /api/server/users` 支持可选 `email` 字段；未新增公开路由。

> **2026-12-10 API 兼容说明**：`/api/research/events/calendar-feed` 与 `/api/research/discovery/research-docs(/detail)` 保持既有路由与响应结构兼容，仅补齐 `original_title` 中文映射与知丘详情附件/分节内容。

## DataHub 内部桥与四通道工具契约

HTTP、入站 MCP、CLI 和 DSH 共用十域 48 项规范业务工具。下段记录 2026-12-03 Phase 2 的历史接口快照。

`POST /api/research/internal/data/business-query` 新增 `InternalToolQuery`（按 `tool_name` + `arguments` 路由至 `DataHub.execute_tool` 并传递 `refresh`/`source`/`allow_fallback`/`purpose`/`quality`/`as_of` 覆盖），与公开 HTTP（`/api/research/data/tools*`）、入站 MCP（`/mcp`）及 `./rwb data` CLI 共用同一 7 域 52 工具契约；`NativeSearchActivity` 同步接纳规范检索工具（`web_search`、`search_research_reports`、`search_announcements`、`get_financial_news`、`get_stock_news`、`get_intel_feed`）及历史只读别名。`ResearchService` 与 `automation/service.py` 在新建/更新提交严格执行 `SELECTABLE`（拒绝新增旧 `datahub_*`），同时兼容已持久化会话、幂等重放与锁定 Automation 的只读延续；未新增公开 HTTP 路由，OpenAPI 保持 454 个操作。

八个股市分析 Skill 由既有能力列表返回，研究消息仍使用现有 `capability_id` 和 `capability_version` 选择相应方法。

## RSI 600-Question Batch A 路由家族（2026-12-31）

`app/research_web/main_parts/routers.py` 新增挂接四组账号隔离 FastAPI 路由（均复用 `resolve_request_principal` 失败关闭 403、`Cache-Control: private, no-store` 与纯标准库 WAL SQLite，零新增第三方依赖）：`app/research_web/rsi_autopilot/routes.py`（`/api/research/rsi-autopilot/*`，8 项：总览、研究指令创建/详情/推进、IC 评审、人工裁决、急停、预算策略）；`app/research_web/rsi_today/routes.py`（`/api/research/rsi-today/*`，5 项：4 区指挥台聚合、独立待决登记与裁决、事件归并入库、中断断点保存与恢复）；`app/research_web/rsi_strategy_studio/routes.py`（`/api/research/rsi-studio/*`，9 项：策略五视图列表/创建/详情/双向补丁、因子库列表/创建/评估、ML Walk-Forward 基准、T-1 行业轮动回测）；`app/research_web/rsi_knowledge/routes.py`（`/api/research/rsi-knowledge/*`，18 项：总览、研报入库与分层晋升、方法谱系登记/关联/失效传播、实体与边管理/可逆合并/多跳冲击仿真、Obsidian 导出与待审批注队列）。全部 40 项接口与新增参数说明同步登记至 `api_parameter_docs.py`、`architecture-map.json` 与文档中心。

## RSI 600-Question Batch B 路由家族（2026-12-31）

`app/research_web/main_parts/routers.py` 继续挂接 Batch B 四组账号隔离 FastAPI 路由（共 41 项，均复用 `resolve_request_principal` 失败关闭 403、`Cache-Control: private, no-store` 与纯标准库 WAL SQLite）：`app/research_web/rsi_deep_research/routes.py`（`/api/research/rsi-deep/*`，7 项：总览、宏观四周期与本土化时钟分析、五类行业景气模板/档案、三表核平估值/隐含预期反推、重复与补充合同订单去重核查）；`app/research_web/rsi_portfolio/routes.py`（`/api/research/rsi-portfolio/*`，12 项：总览、模拟与个人只读账户建账/事件账本/快照/跨日缺口对账，严格 `live_execution_enabled=False`、多层穿透风控与最优减仓方案、机会池与强制反证不可变决策书、TWR/MWR 分层人机归因）；`app/research_web/rsi_personal_exam/routes.py`（`/api/research/rsi-personal/*`，20 项：总览、分层投资手册/硬红线豁免拦截/事前检查、可撤销长期记忆及派生传播清理、三池独立盲评考场/退库与成对盲评、个人投研流程模板创建/三阶干跑/分支局部对比）；`app/research_web/rsi_matrix/routes.py`（`/api/research/rsi-matrix/*`，2 项只读接口：`GET /audit` 八大支柱与 `mode=ro` SQLite 实时租户自检、`GET /questions` Q1–Q600 分页检索台账）。全部接口与新增参数说明同步登记至 `api_parameter_docs.py`、`architecture-map.json` 与文档中心。

## Vibe Investing Batch 1 路由家族（2027-01-01）

`app/research_web/main_parts/routers.py` 新增挂接两组账号隔离 FastAPI 路由（共 15 项，均复用 `resolve_request_principal` 失败关闭 403、`Cache-Control: private, no-store` 与纯标准库 SQLite，零新增第三方依赖）：`app/research_web/vibe_workspace/routes.py`（`/api/research/vibe-workspace/*`，11 项：持久化工作区列表/创建/详情/论点更新、路径隔离产物与只读脚本读写、并行子代理登记/状态更新/原文插话纠偏、零外链沙箱 HTML 仪表盘编译、按需 Skill 路由与预算节省估算）；`app/research_web/rsi_live_bridge/routes.py`（`/api/research/rsi-live-bridge/*`，4 项只读接口：本地 PIT 湖/月度库状态探测、三表估值真数预填、T-1 真实行业轮动面板回测与预测核销人工确认提示 `auto_settled=False`）。全部接口与新增参数 `query:kind` 同步登记至 `api_parameter_docs.py`、`architecture-map.json` 与文档中心。

## Vibe Investing Batch 2 路由家族（2027-01-01）

`app/research_web/main_parts/routers.py` 继续挂接两组账号隔离 FastAPI 路由（共 8 项，均复用 `resolve_request_principal` 失败关闭 403 与 `Cache-Control: private, no-store`）：`app/research_web/rsi_alphapurify/routes.py`（`/api/research/rsi-alphapurify/*`，4 项：44 种 Polars 因子提纯方法目录、多步提纯流水线、动态权漂 T-1 分层白盒回测及任意 `(date, quantile)` 成分贡献透明表、Pearson/Spearman 暴露矩阵与 Fama-MacBeth 归因，经授权在 `requirements/web.in`/`web.lock` 锁定 `polars==2.2.0`）；`app/research_web/rsi_shadow/routes.py`（`/api/research/rsi-shadow/*`，4 项：个人券商交割单 UTF-8-SIG/GBK 导入与 SHA-256 去重、租户隔离总览、首次偏离识别与单变量规则反事实重放、30/90 天现金缺口日历，SQLite 硬件约 `CHECK (live_execution_enabled = 0)` 零实盘执行权限）；另挂接 `app/research_web/rsi_evolution_lab/routes.py`（`/api/research/evolution-lab/{pilots,pilots/{pilot_id}/run}`，2 项：零交易成本严格 T-1 PIT 最小自进化实证台，覆盖中证红利 H00922 与国家队宽基 ETF 净申赎双试点及 `<1s` 实时参数重跑，新增 `path:pilot_id`）、`app/research_web/rsi_agent_hud/routes.py`（`/api/research/agent-hud/{snapshot,stream,dispatch,emergency-stop}`，4 项：虚拟研究所五大条线边缘 HUD、SSE 实时流、联合编队派发与全局急停，严格 `live_execution_enabled=0` 与 `X-Research-User-Action: ?1`）及 `app/research_web/rsi_kline_annotator/routes.py`（`GET/POST /api/research/f5-kline/{symbol}/ai-draw`，2 项：0 Token 确定性 K 线结构与白盒 PIT 择时标注引擎，含 `support_resistance`/`bos_points`/`fvg_zones`/`order_blocks`/`timing_zones`/`accuracy_stats`）。全部接口同步登记至 `architecture-map.json` 与文档中心。

## 常驻状态与网关健康解耦（2026-12-02）

18088 开发预览的 `GET /api/research/resident` 另提供 [报告活动诊断](../../research-web-dev-preview.md#18088-报告活动诊断)。`report_activity_witness.state` 在持久等待时为 `waiting`。执行中、证据不足或旧服务未返回此字段时，维护方须保留现场。此字段不改变全局活动判定、报告状态或发布准入。

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"沿用现有 resident 只读端点和报告运行时，18088 附加任务与持久等待的分类，无新增路由、服务、存储写入或维护权限。","diagrams":[]} -->

`/api/research/resident` 与网关 `/api/server/health` 同步支持 `deploy-journal.json` 维护状态与 `<home>/resident/service.json` 配置读取；`revision` 按 `RESEARCH_RESIDENT_REVISION` -> `.rwb-release.json` -> `install/manifest.json` -> 活跃常驻槽位 Git `HEAD` 顺序解析，避免在 Web 子进程环境变量中强行注入 `RESEARCH_RESIDENT_REVISION`。`LegacyBinding` 与 `multiuser/resident.py` 在发现 `<home>/current` 时优先解析当前槽位、读取 `service.json` 并按配置绑定私有网关端口，同时保持现有代理路由集合不变。

## 响应模型只用于文档（2026-11-24）

`app/research_web/schemas_responses.py` 的模型通过
`responses={200: {"model": ...}}`（或对应成功码）挂到路由，仅用于生成 OpenAPI；
**不得**改用 `response_model`。原因：`response_model` 在运行时校验并丢弃未声明字段，
会改变现有响应（部分处理函数保留旧客户端依赖的额外键）。文档模型一律
`extra="allow"`，字段列表是已知子集，不宣称穷尽。

当前已登记命名 `$ref` 2xx 响应结构共 9 个操作：`GET`/`PUT /api/research/appearance`（`AppearanceStateDoc`）、`/data/queries`（POST/GET/详情/取消）与
`/assets/observations`（POST/GET/详情）。其余 445 个操作仍未声明命名 `$ref` 2xx schema（含 `local_store/routes.py` 3 条路由），
在 OpenAPI 中保持 `未记载`，不用同类接口推断。

回归：`tests/research_web/test_workbench_operations.py::test_desk_query_response_models_document_shape_without_filtering_runtime`
同时断言 schema 已登记与响应仍为原始投影；`test_asset_loading.py` 覆盖资产侧运行时。

## 参数说明词汇表（2026-11-25）

`app/research_web/api_parameter_docs.py` 在 `create_app` 上安装一个只写 OpenAPI 的补充层：
按 `location:name` 覆盖全部操作参数；同一名称在路由族中语义不同时，用路径前缀覆盖
（例如 `did` 在数据集与档案、`code` 在证券与 OAuth、`state` 在业务状态与 OAuth）。
它不参与请求解析或响应序列化，已有 `description` 不会被覆盖。

当前覆盖 433 个业务参数用法（含 `local_store` 的 `path:dataset_id`、`query:symbol`、`query:limit` 等），静态资源路径不列入手册。
词汇表条目必须对应真实参数：
`tests/research_web/test_api_parameter_docs.py` 在缺少说明、死条目或前缀覆盖不再匹配时失败；
`test_api.py` 保留原接口合同。手册生成器直接读取 OpenAPI，因此同一份词汇表同时进入
`/openapi.json` 与 API Manual。

Fed RSS 预览入口为 `POST /api/research/discovery/registered-feeds/fed`，接收本人 `session_id`、可选已冻结 `dataset_id` 和 `horizon`；来源固定为 DataHub `ext_fed/news`。保存沿原 `/discovery/tracks`，手动运行使用 `POST /discovery/tracks/{id}/run`（`expected_version`、UUID `request_id`），历史使用 `GET /discovery/tracks/{id}/runs`。沿既有本人归属、宿主跟踪开关和明确用户动作校验，不开放通用 Automation 或任意 URL。

`GET /api/research/release` 读取受管镜像内的不可变发布身份；普通运行返回 `managed:false`。维护控制只使用原容器内私有 Unix socket，不暴露外部写 API；新的受管写请求在维护中返回 `503 release_maintenance`。

## WeKnora 显式公开取数（2026-11-23）

新增两条既有 Host API：`POST /api/research/data/contexts` 接收 Facade 注入的 `grant_id` 与可选 `create`，为本账号授权创建或复用无 DSH 的 Store 上下文；`POST /api/research/data/queries/{query_id}/cancel` 取消准确查询，已完成结果不删、不重发。查询提交、状态和冻结下载继续复用原 `/data/queries` 与 `/sessions/{sid}/datasets/{did}`。HTTP 保留原账号、同源及租户鉴权；MCP 调用额外在 Facade 绑定实际 bearer/grant，不接受模型自选账号根、URL、凭据或原生会话。

旧 `rwb.read` 只暴露四项批准冻结读取；显式登记的 WeKnora 另经本人同意申请 `rwb.data.configured`（主发现范围收敛为 `["rwb.read", "rwb.data.configured"]`，旧 `rwb.data.query` 仅保留作为历史授予兼容别名用于 `status`/`cancel`），提供 7 个 `rwb_*` 协议配套工具与 10 域 48 个业务工具。原授权与刷新不会增权，`status=completed` 与 `data_success` 分开；原字段、缺失、source/as_of/原件摘要与 PIT 限制保留。`workbench.py` 与 `datahub/routes.py` 现直接从 `datahub/task_contracts.py` 导入业务工具契约。路径 inventory 沿原生成器收录至 Atlas；SDK八条条件路由保持，未新增模型、脚本或专业源代理。[完整契约](../../research-web-mcp-datahub.md)

附接 MCP 保全的围栏内复核只调整现有本机操作员 `operate` 的 forward／限定 preparing
恢复顺序，不新增 CLI 模式、业务 HTTP 方法、路径、请求字段或权限。前版健康由原
`Operations.verify(previous=True)` 读取；该校验不提交模型、采集或研究请求。
Trial、完成后回滚和其他阶段不扩大适用范围，见[部署合同](../../research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

本地知识库的固定 Serve 路由检查仅属于 Native 操作员 CLI，不增加业务 HTTP 方法或路径。
9443到18181的私网入口仍使用 WeKnora 自身认证，RWB绑定、当前会话检索与报告scope沿下述原接口；
识别既有8443服务不会扩大网关代理、浏览器同源或模型工具权限。

FinGPT 双入口回滚由本机操作员 CLI 发起，需要已接受版本的完整 SHA。现有本机与网关健康接口核对恢复结果。

FinGPT 的读源工具支持字符偏移量，使用同一授权来源 ID 续读，next_offset 为空时读到末尾。

策略验证常驻验收经正式私网 HTTPS 和已登录的原账号走同一接口，核对导入摘要、统计结果和逐笔分页。

`/api/research/strategy-validation` 提供账号内冻结日线 ZIP 导入、明确运行、历史摘要和逐笔分页。配置冻结与幂等写入见[策略验证](../../research-web-strategy-validation.md#api)。

Radar 时效升级验证继续经本机 `GET /api/research/research-bots` 和历史接口读取，真实验收使用受控临时 Bot。

Radar 解包在外层确实提供 `cache_stale` 时保留该字段，明确过期优先。Research Bot 的历史 Run 可读回采用的缓存标志或来源批次时间及相应准入依据。

常驻升级后用只读 `GET /api/research/runtime` 和 `GET /api/research/research-bots` 分别检查主实例配置与 Bot 列表入口。网关认证和租户限制仍由对应运行实例验证。

`GET/POST /api/research/research-bots` 读取配置和最新摘要或新建停用的 Bot。子路径支持查询发布技能版本、按版本更新、按 `before` 读取最近 20 条运行，以及单独的运行、启停、移除操作。写入沿同源 Host 与 `X-Research-User-Action: ?1` 并核对内置研究运行时归属。手动运行携带版本及 UUID 请求标识，原请求重放返回原 Run。通用日程与 Claw 日程入口拒绝管理 Bot。

网关源码迁移通过本地 `rwb resident` 操作员命令执行。迁移事务未结时，网关启动拒绝加载账号存储及 HTTP 服务。

`POST /api/research/events/initial-batch[/preview]` 与 `POST /api/research/market-scores/initial-evidence[/preview]` 要求明确动作，预检不写入；`GET /api/research/market-scores/initial-evidence` 读取已有证据，不触发取源。

市场V2切换等待仅发生在Native操作员，不增加接口、请求字段或权限；原手动事件明确意图和Host校验不变。

私网事件写操作保留已有 `X-Research-User-Action: ?1` 到Host；缺失/非法值不转换成合法意图，
认证及同源/账号绑定不变。没有新增HTTP方法、路径或请求字段，Host原明确动作校验仍是最终门。

## WeKnora 资料 API（2026-11-06）

`KnowledgeTeamItems.list_team_items` 是供 System 调用的异步内部方法。调用方传入 `actor_id`、`team_id` 和 `project_id`，并在构造时注入同步索引查询。每项仅返回 `team_id`、`project_id`、`kind`、`object_id`、`version`、`author_id` 和可为空的 `owner_id`。缺少索引、格式错误或查询失败报 503，身份或项目不符报 403，复查时有效快照变化报 409。未增加 HTTP 路由。

同一入口的 `parse` 接收 `source_id`、`path`、`version`、`sha256` 及可选 `offset`、`limit`，返回原文、章节、位置和下一页偏移。

`POST /api/research/knowledge/sync/scan` 接受 `mode` 为 `inventory` 或 `register` 及 1–128 个 `paths`。按顺序返回判重、版本、失败码与批次统计。查询或撤销登记时须提供明确动作头、`source_id` 和 `batch_id`，分别指定 `mode` 为 `batch` 或 `undo`。空对象仍触发原主动同步。详见[资料合同](../../research-web-weknora.md#l0-批量盘点和引用登记)。

原 `POST /api/research/sessions/{sid}/messages` 的 Prompt 可携带 `knowledge_scope_id`，该字段要求 `X-Research-User-Action: ?1`，仅用于新会话首轮。知识工具仍只有 query 与 hit_id 两种模型输入；内部 DataKey 回调从持久 grant 选择正式分支，并核对原生桥从执行元数据注入的 `X-Research-Native-Session` 与获准根会话一致。模型自选 scope、伪装 caller 或复用另一请求命中均拒绝；正式失败不重试普通 current。新字段和权限条件没有新增路由、数据库或执行器，详见[单轮合同](../../research-web-weknora.md#host-批准范围的单轮研究)。

当前研究 `POST /freeze` 接受可选 `attributions`。用户主动 `POST /read` 使用 `mode="attribution"` 读取同一会话的标注并按原件摘要去重。可传 `relation_at` 按用户标注的有效区间和可得时间筛选待核关系。`mode="security_candidates"` 仅按用户操作提供当前账号天软 A 股离线目录候选，按截断前数量判断歧义。详见[证据合同](../../research-web-weknora.md#当前证据的提出者与转述路径)。

在 `mode="attribution"` 下可用 `cited_hit_id` 限定所选证据中的原始或转述命中，并可同时传 `relation_at`。结果按冻结标注返回从 0 起的 `claim_index` 和 `citation_role`，转述另带从 1 起的 `relay_position`。省略命中 ID 时沿用原响应。

认证域 `/api/research/knowledge` 提供状态、绑定、库列表、范围、检索、读取及证据冻结／下载；`POST /login` 以 `{email, password}` 登录已有WeKnora账号，再沿既有bind核验身份和保存JWT，原JWT高级绑定保留，不代用户注册。`GET /sync` 读取状态，`POST /sync/config` 以 `knowledge_base_id`／`enabled` 配置固定目录，`POST /sync/scan` 显式扫描。详见[完整接口表](../../research-web-weknora.md#接口与权限)。状态不探测上游；登录／绑定、同步配置／扫描、scope及freeze要求明确用户动作，不接受任意owner、root或上游地址，密码不保存或回显。当前检索／读取分别使用 `{session_id, query}`／`{session_id, hit_id}`，冻结使用 `{session_id, hit_ids}`；旧报告路径保留scope批准。内部 `/api/research/internal/data/knowledge-query` 与 `/knowledge-read` 沿原DataKey、可信会话与来源准入，仅接受会话 query/read 协议，正式 scope 由 Host grant 派生，不开放模型指定范围或写入口。现有四项只读MCP不变，不因新增HTTP扩大OAuth scope。[API Atlas](../../../outputs/research-web-architecture/api-atlas.html)从字面量路由清单生成。

统一导航只增加显式本机维护CLI apply-navigation-ui，不增加HTTP业务接口、代理路径或权限。导航产品API保持b192字节；source/tool资格、双向实际MCP关闭和账号数据保全均由原v4维护链认证。

## 事件部署与既有网关代理（2026-11-05）

事件产品 API 继续经过现有通用 `/api/research/*` 网关代理，认证、账号后端选择与 Host 写操作合同保持；此次维护 profile 不增加网关路由许可，也不将事件 API 提升为维护权限。`apply-events` 是显式 Native 维护 CLI，不能从浏览器请求、事件材料或模型输出触发部署。

事件、日历与六维评分的源码入口可用不表示当前常驻已切换；登录后各入口、数据保全和采集日程关闭需要现场验收，详见[部署合同](../../research-web-gateway-upgrade.md)。

能力中心三分类不新增API。旧kind查询、method_ids和插件/MCP接口兼容；原copy操作对历史method生成普通skill草稿，需经原检查发布，原method版本不改写。

事件研究API分为 `/api/research/events`、`/api/research/event-studies` 与
`/api/research/market-scores`。事件／日历／代理／因子注册仅接收账号已有原件引用，写操作需要
明确用户动作、固定长度且不超过64KiB的请求，并使用相应幂等／版本合同。封存与独立评估、
描述统计及已存结果读取／导出分别操作；历史研究分不启用生产分或仓位。精确路径由API Atlas
按源码列出，字段与权限见[集成合同](../../research-web-event-research.md)。

API Atlas 静态清单保留关闭时6项通用catchall，新增启用时12项research/framework代理，逐条标记条件。检查器仅接受原Gateway固定literal方法、路径和完整条件块，动态表达式／别名／新增语法失败关闭。另列8项锁定SDK2.2与RWB浏览器路由合同，由隔离Python测试精确比较实际整套路由集合；ASGI methods=null不等于全部HTTP操作获准，该声明不计入静态扫描或部署验收。

## 可选私网入站 MCP

启用后提供 `/mcp`，授权服务元数据、`/.well-known/oauth-protected-resource/mcp`、`/authorize`、`/token`、`/revoke` 及浏览器同意/应用撤权页面。固定公开客户端 `rwb-codex-native`、scope `rwb.read`，不开放 DCR/CIMD。四工具为 `rwb_capabilities_list`、`rwb_datasets_list`、`rwb_dataset_read`、`rwb_source_read`；请求 64 KiB、响应 256 KiB、默认 100/最多 500 行、文本最多 12000 字符。OAuth 与对象合同见[入站 MCP](../../research-web-mcp-facade.md)，不能用浏览器 Cookie 冒充 bearer。

`/mcp` 的协议消息使用 POST；GET 在 SDK bearer/scope 和 Host/Origin 检查后及时返回 405、`Allow: POST`，不启动持久 SSE。8 项路由注册合同保持，`methods=null` 不代表允许所有动词。OAuth 授权码兑换和刷新轮换的临时存储故障返回 503 `temporarily_unavailable`；授权请求创建故障由 SDK 返回带同名错误、state 和 issuer 的已验证回调，不伪装为用户拒绝或无效授权，不自动重试未知结果。

## successor 是封闭维护 CLI（2026-10-31）

新增维护命令 `handoff-trial-retirement` 要求固定 90e／旧 phase、原 journal SHA-256 和 dev／ino；`apply-trial-retirement-v2 --trial-terminal-receipt` 则要求原 successor 已完成的退役／b800 rollback 回执、无新工作和新资格。它们复用原维护控制面、小型 pyz 与 `recover`，不新增浏览器维护权限、业务 HTTP、研究工具、模型发送或依赖；quarantine 不能通过业务请求清除或绕过。

三锁、lease、DB EX 和每事务 8 项有界 spawn 意图由操作员验证，普通请求不能自报已排空或补写 acceptance。原 15 账号授权仍冻结；终态后 admin＋新 test 的账号清理沿独立受控操作，不混入 handoff 参数。精确参数和错误恢复语义见[successor CLI 合同](../../research-web-trial-successor-handoff.md)，接口存在不代表现场或跨平台验收完成。

## 试验退役属于维护 CLI（2026-10-30）

历史试验退役不新增 HTTP、研究工具或跨租户 API。既有 Native 操作员的 `apply-trial-retirement` 接收 `--home`、`--source`、私有 `--trial-manifest`、维护模块规范 JSON 的 `--trial-manifest-sha256` 和私有 `--trial-backup-parent`；摘要用于绑定复核内容，不接受模型输出自声明授权。目标产品固定，执行器另行评审，恢复沿既有 `recover`。

普通账号请求不能通过此模式取得维护权限；账号根、会话及受保护配置须匹配明确授权。具体 CLI 前提与失败状态见[维护合同](../../research-web-trial-discard.md)，接口清单不表示该模式已经现场验收。

本轮无新HTTP字段或路径；PreviewRequest/ConfirmRequest等为内部typing合同，API仍由原strict模型验证。客户端换账户不复用前账户File控件或响应，服务器认证与Idempotency-Key合同保持。

自选原创建端点成功后，前端以账户绑定metadata事件重读原GET /watchlists；不增加HTTP路径、不改sameAsset分支或权限。首建与后续新建均进入导入目标选项，显式换目标仍需重新冻结。

新增POST /api/research/watchlists/{watchlist_id}/imports/preview 与 /imports/{import_id}/confirm；严格JSON、不接受owner/root，确认要求Idempotency-Key与冻结digest，目录/目标/TTL变化409零新增；旧端点保持。API Atlas同步源码声明，完整请求/响应及预算见[自选导入](../../research-web-watchlist-import.md)。

报告工作台通过 report-runs/editor/periods 读取期次，从 report-workflows/{workflow_id}/editor 建稿；另提供 `GET /api/research/report-runs/editor/sources`（支持可选 `kind`、`q` 筛选，保持无参 100% 兼容）只读汇总当前账号已有研究成果——在既有资产观察（`observation`）、研究档案（`dossier`）、策略验证（`strategy_run`）、研究框架（`framework`）之外，新增聚合 FinGPT 会话/工作区产物/笔记（`fingpt`，自动脱敏密钥）、Logic OS 活跃主线与标的档案（`logic`）、市场缓存快照与跨资产汇总（`market`，无缓存优雅返回空）、情报知识原件与快讯/研报/日历抓取快照（`intel`，以 `meta.source_kind` 严格区分 `knowledge_original` 与 `capture_snapshot`）及策略 PIT 五态土壤/申万 31 行业轮动/脱敏活跃持仓（`strategy`，仅以 `pit_lake.open_readonly` `mode=ro` 读取、零 `research_engine` 导入、仅含代码/名称/方向且外盘未挂载静默降级），`POST /api/research/report-runs/editor/create` 支持从零创建、模板、研究成果（支持上述全部 9 类来源解析为结构化章节与来源溯源元数据）与历史更新四种建稿，`POST /api/research/report-runs/editor/upload` 支持上传 `.docx`/`.pptx`/`.xlsx` 原稿及可选配套 `.xlsx` 底稿并自动解析结构摘要；`GET/POST/PATCH/DELETE /api/research/report-templates`、`POST /api/research/report-templates/extract` 与 `POST /api/research/report-templates/{template_id}/apply` 提供单/多期报告与 Excel 联合智能模板提取、六维模板管理及跨项目组合建稿；`PATCH /api/research/report-templates/{template_id}/bindings`、`POST /api/research/report-templates/{template_id}/smart-update`、`POST /api/research/report-runs/{run_id}/smart-update/apply-item` 及 `GET/POST/PATCH/DELETE /api/research/report-style-rules` 提供数据绑定与歧义确认、跨期智能更新（含正负反转定位、原图保留与权限控制）及写作风格与长期修改规则库；`GET/PUT /api/research/report-workflows/{workflow_id}/orchestration`、`GET/POST/PATCH /api/research/report-runs/{run_id}/collaborations` 与 `POST /api/research/report-runs/{run_id}/save-as-workflow` 提供 L0–L5 研究深度、研究所分工、能力四档约束、执行中动态追加单章节协作与「保存为生产流程」复用；`GET/PUT /api/research/report-workflows/{workflow_id}/production-control`、`POST /api/research/report-workflows/{workflow_id}/signals`、`POST /api/research/report-runs/{run_id}/recovery/diagnose`、`GET /api/research/report-runs/{run_id}/budget` 与 `POST /api/research/report-runs/{run_id}/usage` 提供组合条件防重入调度、断点诊断备选接力与费用/时间预算账本熔断；`GET/PUT /api/research/report-workflows/{workflow_id}/quality-policy`、`POST /api/research/report-runs/{run_id}/quality-check`、`GET /api/research/report-runs/{run_id}/review-pack`、`POST /api/research/report-runs/{run_id}/quality-issues/{issue_id}/resolve` 与 `POST/PATCH /api/research/report-runs/{run_id}/annotations*` 提供 8 维自动质检、6 项独立状态机、版本差异与原位批注复核；`GET/PUT /api/research/report-workflows/{workflow_id}/access-policy`、`GET /api/research/report-runs/{run_id}/collaboration`、`POST /api/research/report-runs/{run_id}/shares`、`POST /api/research/report-runs/{run_id}/shares/{grant_id}/revoke`、`POST /api/research/report-runs/{run_id}/access-check`、`POST /api/research/report-runs/{run_id}/chapters` 与 `POST /api/research/report-runs/{run_id}/conflicts*` 提供个人私有/团队共享空间策略、15 项细粒度共享与即时撤权、主笔分章派单与多人/Agent 并发合稿写回；`GET/PUT /api/research/report-workflows/{workflow_id}/knowledge-policy`、`POST /api/research/report-runs/{run_id}/knowledge-ingest`、`GET /api/research/report-library/search`、`GET /api/research/report-viewpoints`、`GET /api/research/report-viewpoints/trace`、`PATCH /api/research/report-viewpoints/{viewpoint_id}` 与 `POST /api/research/report-viewpoints/{viewpoint_id}/verify` 提供统一报告库多维权限一致检索、知识库增量提取入库与跨期观点验证复盘及最早判断溯源；`GET/POST/DELETE /api/research/report-workflows/{workflow_id}/delivery-plans*`、`GET /api/research/report-runs/{run_id}/deliveries`、`POST /api/research/report-runs/{run_id}/deliveries/execute` 与 `POST /api/research/report-runs/{run_id}/deliveries/{delivery_id}/retry-failed` 提供可复用多目标交付方案、逐目标权限/定稿校验与仅重试未成功目标。文件修订带 revision，Office 回传另带来源 base，送审核对全部文件摘要，审阅核对 expected_updated_at。读取、历史验收、发布、探测、取消、受理核对和日程继续用原 report-workflows/report-runs API；后台准入和权限仍为权威。另在 Phase 2（方案一）新增原生 Office 插件与 Web 阅读器协同接口：`GET /office-addin` 与 `GET /office-addin/`（在 `main.py` 以 Office 兼容 CSP 提供静态侧栏入口）、`GET /api/research/office-addin/bootstrap`（聚合非 `desktop_app` 外置 Harness、已确认写作规则、活跃期次与本机 Office 能力）、`GET /api/research/office-addin/manifest.xml`（生成支持 Word/Excel/PowerPoint 三宿主的统一 XML 清单并严格校验 HTTPS/localhost `origin`）、`GET/DELETE /api/research/office-addin/threads/{doc_key}`（每文档持久化多轮线程，历史轮次 `harness_id`/`model` 不可变，清空须带 `X-Research-User-Action: ?1`）、`POST /api/research/office-addin/stream`（SSE 流式返回 `step`/`delta`/`operations`/`done`/`error` 与确定性数值核对）、`POST /api/research/report-runs/{run_id}/companion/apply-operations`（`X-Research-User-Action: ?1`，将 Web 纸面内联修订原子写回 `.docx` 并保留乐观并发与定稿 `409` 锁）及 `POST /api/research/report-runs/{run_id}/open-in-office`（`X-Research-User-Action: ?1`，macOS 安全校验产物路径后唤起本机 Office，非 macOS 返回 `409 unsupported_platform`）。在 Phase 3 补齐定期自动化、确定性规则核验与全站真渠道交付闭环：`GET /api/research/report-runs/{run_id}/refresh-status` 与 `POST /api/research/report-runs/{run_id}/refresh-data`（`X-Research-User-Action: ?1`，Mac 原生只读 `pit_lake` + 市场缓存生成不可变 `datahub-refresh-snapshot.json` SHA-256 快照、Excel 上传智能更新引导、Wind Excel 平台无环境诚实返回 `409 platform_unavailable`，零新增后台守护进程）、`POST /api/research/report-runs/{run_id}/rules-check`（`X-Research-User-Action: ?1`，零 LLM 确定性 5 维规则核验，零 `reporting/` 或 `research_engine/` 导入）、`GET /api/research/report-runs/delivery-channels`（只读返回工作台已配置 `DeliveryChannelStore` 渠道列表且不暴露密钥或 endpoint）、`POST /api/research/report-runs/{run_id}/deliveries/preview`（无副作用 `dry_run` 预览，逐目标校验定稿/4A ACL/渠道配置与 SHA-256，真推送经 `DeliveryTransport` 分发且失败项可由 `retry-failed` 局部重试）及 `POST /api/research/report-runs/{run_id}/viewpoints/sync-logic`（`X-Research-User-Action: ?1`，仅已定稿报告幂等同步观点至 Logic OS，未挂载时安全降级）。

## 研究场景首批（2026-10-27）

`GET /api/research/scenarios`只投影八场景及当前能力／执行准入；`POST /api/research/handoffs`保留原调用，新增明确场景、规范主体、截止、已取得资料／观察及研究问题；`GET /api/research/handoff-requests/{request_key}`只查询原意图。完整请求幂等，改变参数409；未知创建不自动重建，准备不调用研究模型。实际消息的场景回执由服务端核验并绑定到原原生提示及质量合同，不接受客户端自报资格。

正文型详情、回执和幂等重放均重新核验来源链；撤权时返回不含摘要／摘录的安全状态，不更换原创建意图。仅在创建锁内确认不存在意图的输入拒绝，才返回`handoff_outcome=not_created`供客户端恢复编辑；普通404、网络未知或已有意图冲突不能据此重新创建。

现有账号下新增资产研究资料域：`GET /api/research/assets/research/catalog`、`GET /evidence/{source_session_id}`、`POST /preview`、`POST /import/{observation_id}`、`GET /template/{observation_id}`（后四项同前缀`/api/research/assets/research`）。预览／原件／模板不执行模型；导入是明确用户动作，窄入口只接受有界结构化研究资料，不扩大通用上传类型。所有对象、引用、原件摘要和定位由服务器核对，权限未知或撤销拒绝。准确请求字段及错误见[场景合同](../../research-web-scenario-handoffs.md)、[资产研究资料](../../research-web-asset-research.md)；完整接口同步至API Atlas。

`POST /api/research/assets/observations/{observation_id}/minute-bars`：认证内封闭cycle=1m/5m/15m/30m/60m/120m、adjustment=none/qfq/hfq、严格布尔refresh。按账号观察身份选择最近市场日与固定有界窗口，经Workspace→DataHub→Broker→天软；不接受来源/任意公式/路径。派生快照复用asset_history隔离与哈希链，不能命中普通原生查询缓存。缓存60秒重验全部源及派生授权；任务计入原活动见证，取消消费者不伪报SDK空闲。

`POST /api/research/assets/observations/{observation_id}/intraday`：认证内只接受可选严格布尔refresh；由当前账号观察解析证券和session，返回最近实际市场日分钟快照、单位、累计均价及覆盖说明。不接收任意日期、公式、来源、路径或账号；动态授权/维护准入每次复核。空成功清图，失败可重试并保留已显示旧快照。

天软报价单位修复只在 CJPY 0.5.2、显式沪深股票身份和实际 day 周期均核实时，为新 market_snapshot 原生 vol/amount 带出 share/元及独立字段字典证据。与原日线相同的100股/手仅在展示层执行；原始 rows/raw、旧冻结、其他SDK/资产/别名保持不变，无新节点、HTTP、依赖或研究引擎。

全市场广度组合仅新增封闭本机CLI apply-market-breadth，不新增业务HTTP入口或租户权限。普通resident active必须明确false；PR237已有分项诊断不能反向补齐旧b800缺失的见证，也不构成恢复执行API。

既有 resident API 在真实冷服务首次来源调用前可观察已初始化的空请求表；没有新增端点或字段。缺失属性及其他异常仍归约未知，来源请求进行中仍为忙，不引入查询时初始化或权限放宽。

现有 `GET /api/research/resident` 附带固定、无秘密的 `activity_witness`，列出各 Host 检查与来源的运行/清理状态；未知不得同时被归约为 `active=false`。没有新增 HTTP 路由或执行型恢复 API；内部只读 inspect 不能授予维护准入，旧客户端的普通活动门保持。

v2只增加明确paired flags的本机受审CLI命令，沿已有GET刷新Host缓存；无HTTP新路由、Header/Cookie覆盖或force参数，普通租户/能力与已发布v1行为保持。

现有周报创建/运行/retry路径保持；retry对新协议已知未RPC状态可显式继续，对旧未知/已尝试状态仍只核查观察，未新增force或模型可传scope参数。内部skill-preflight响应可带Host input_policy=weekly-frozen-inputs-v1及逐文件read_paths，经JS传给Python；普通capability/dataset目录协议兼容，缺失/未知策略与非法路径拒绝。

行情读数重排“收幅开高低均量换振额”不改变观察、历史任务或DataHub的HTTP路径、请求和冻结响应。已存在assetIdentity与field.unit只用于显示股/手及万/亿；原data-*事件、ARIA角色和月K计算保持，单位/币种通过title保留。

全市场预览部署配置仅增加本机受审CLI命令，不新增HTTP接口或扩大租户权限。现有market GET只读、POST维护准入及持仓预览→用户确认保存保持；profile后台空闲检查不通过时不启动切换。

新增封闭操作员CLI `apply-assets-v9`，固定产品b500fcbe、前版b4384470和新reader哈希；不接受任意公式/目标覆盖，不新增HTTP或权限。reader保留压缩8MB、总展开64MB及完整性检查，单job明确16MB。

apply-assets-v8仅为原Native操作员的封闭CLI分派，无新增HTTP、账号权限或任意SHA参数。固定前版b4384470和包含PR216/217/219的真实合并组合；旧v1-v7及其它固定入口保持，实际切换仍需全部资格、空闲与保全证据。

`POST /api/research/report-workflows/{workflow_id}/historical-acceptance-runs` 只为已发布华安Wind Excel周报创建非正式验收Run，重查当前绑定主管理员资格；普通`/runs`默认formal。用途由Host固定并冻结，不接受模型或snapshot字段提升；重试/恢复保持，未知提交不得重复。该入口不修改正式稿和日程权限。

资产图表“幅”合并显示复用既有历史响应，不新增 HTTP、查询参数或字段，不修改观察/历史任务与冻结合同；百分比及价差继续在前端按上一同周期收盘计算。

`apply-etf-weekly-v2` 为封闭操作员CLI分派，前版5343e18d、组合产品56709a8d，不新增HTTP、账号权限或任意目标参数。v1入口保留；新增产品须在最终验证后明确授权部署，周报日程关闭。

`apply-etf-weekly` 为固定Native操作员CLI模式，前版5343e18d、产品988046d；不增加HTTP端点、账号权限或任意目标覆盖。实际执行须另行明确授权，并沿原version4保全/恢复；不触发周报生产或启用日程。

## 今日发现接口（2026-10-23）

新增统一前缀/api/research/discovery：GET feed、handoffs、requests/{request_id}、handoffs/{handoff_id}、tracks；POST prepare、handoffs/{handoff_id}/execute、tracks、tracks/{track_id}/enable与disable。11条声明由真实routes.py和API Atlas逐项登记，新增GET /selection（feed_id/theme_id/horizon）只从当前用户owned预览选择读取完整详情、返回独立scope feed，不写Store/创建会话/调用模型、不污染首页；网关另有GET /api/server/discovery-tracking-status只读当前认证账号恢复状态，不返回其他用户或启动后端。写操作要求原同源认证及X-Research-User-Action:?1；选择只用Host登记ID，不接收客户端正文/URL/归属。GET恢复不创建/配置/发送DSH；启停验证定义版本，泛用Automation接口仍受tenant拒绝。请求/响应及失败状态见[完整合同](../../research-web-discovery.md)。


2026-10-23：`apply-market-terminal`是封闭本机操作员命令，不新增HTTP或租户权限。主实例与网关仍通过原认证／租户／维护门，GET市场空闲见证不采集上游；组合预览／确认和现有研究、资讯、周报接口合同保持。固定候选、原三CI和实际切换另证，见[部署合同](../../research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。

## 筹码输入与偏好可选字段（2026-10-23）

原POST history-jobs正文可选严格布尔 `include_chip_inputs`，缺省false，仅固定tinysoft可设true；响应在true时带同名字段。重复幂等键必须保留语义，retry_of必须保留原旗标、截止、范围、来源和复权。进度phase=chip_inputs时带chip_batches_total/completed。没有新增HTTP路径；取消、排空、归属和冻结检查保持。

原GET/PUT chart-preferences增可选chip_settings对象；旧panels正文仍兼容且保留已有设置。只接受algorithm(triangle/uniform)、decay(0–10)、peakUpperPct/peakLowerPct(0–100)、showPeak/overlayEnabled(布尔)、ageShort/ageMiddle/ageLong/overlayDays(1–10000整数)、visibleAges(唯一合法枚举)；龄阈值严格递增。非法/超大JSON整数返回校验错误，不产生500或隐式转换。


资产v5索引修复只改变Native操作员的内部verify_primary读取绑定，不新增HTTP、CLI参数、账号权限或请求格式；合流PR188后API inventory为321声明／318唯一接口，新增路径按研究仓原合同保留。64 MiB业务读取与1 MB部署元数据明确分开，旧profile不变。阅读页使用已提交组合产品88ef3817，v5一行读取修复另指8f2cb39a；当前PAYLOAD为88ef、PREVIOUS仍51f09。旧a114三CI全PASS不认证新组合，文档与本机结果也不表示常驻已切换。

资产交互v5（2026-10-22）增加的是操作员CLI封闭命令apply-assets-v5，不新增HTTP、请求参数或权限入口。原目录search、区块load、历史as_of及账号／会话归属合同保持，API inventory仍为318条源码声明／315个唯一接口；Atlas只将源码链接固定到PR185真实merge9bc4。最终部署资格与固定旧51f09的恢复见[操作合同](../../research-web-gateway-upgrade.md#资产交互与数据-v5-2026-10-22)，HTTP或产品CI成功不表示v5已切换。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 该封闭部署事务本身不新增服务、HTTP、持久格式或依赖；它沿用当时已审的图与 API Atlas，不要求重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

## 资产目录搜索与区块按需加载

国金上游明确拒绝授权后，同账号、配置修订和表的旧目录不得再出现在搜索结果中，包括美股优先批次和完整目录。暂时网络失败仍允许同授权的 `stale`。

2026-10-22新增两条既有认证Host端点；目录没有研究会话或模型副作用，区块沿原观察／会话的DataHub快照归属。

| 方法 | 路径 | 合同 |
| --- | --- | --- |
| GET | `/api/research/assets/search?q=&limit=20` | q最多80字符，limit为1至50、默认20；200返回当前目录状态与最多limit个匹配项，冷启动合并后台加载 |
| POST | `/api/research/assets/observations/{observation_id}/blocks/{block}/load` | 必需Idempotency-Key；受理202和原公开观察投影，支持旧观察缺块补建与缓存命中 |

搜索响应保留items、status（loading／ready／stale／error／unavailable）、total_count、provider、limitations及安全failure_code；正常／缓存响应另含matched_count、as_of、retrieved_at，不可用时这些元数据可省略。total_count是完整目录数量，不是返回候选数。目录24小时内且账号／配置授权指纹相同才可复用；过期可返回stale并后台刷新，失败有重试节流，配置或授权变化禁止回传旧items。冷启动loading和202都不是数据完整／成功证明，HTTP请求取消也不使真实SDK Future变成空闲。

load正文只允许`source`（可省略或auto／封闭来源ID）、`refresh`（默认false）、完整ISO日期对`start_date/end_date`。日期只接受history／activity／margin且开始不晚于结束，半对／非法日期／额外字段拒绝。允许区块为overview／history／valuation／financials／activity／margin／holders／research／industry／holder_details／events；news和announcements继续独立阅读，不由该入口重复查询。旧create和refresh端点不移除。

新缺失activity／margin省略日期时，以上海时区当日或保存end_date为截止、向前59日生成完整60日范围并持久到section_ranges；已有显式范围不覆盖。events不接受新增RangeBlock参数，内部按保存截止日或当日派生60日业务区间，避免仅有end_date的无效Provider请求。旧create／refresh已存日期语义保持，财务使用报告期／公布日而非该行情窗口。

缺失overview／history默认tinysoft，其余缺失业务块默认auto；已有观察沿保存的section_sources或原source，显式source变化作为新查询条件并保存，不能返回另一来源的缓存。普通区块同来源／范围15分钟内复用，refresh=true绕过缓存；auto按dataset真实实现选源，显式来源无隐式fallback。history已有规范版本时只能读取旧快照，更改来源／区间或refresh须走历史任务，不能覆盖冻结数据。

初始观察、旧refresh和新load共用区块锁。同块同条件加载合并；加载中来源／区间冲突409，同一Idempotency-Key换区块、来源、范围或refresh条件也409，原有效任务继续。每次成功受理，包括缓存与合并，先持久键摘要和正文签名；保存失败503 `asset_observation_save_failed`，不启动新查询，并仅原位回滚本次修改，保留其他活动对象。公开响应隐藏内部键、原request和sample；失败保留旧dataset与本次失败，客户端不能把旧值当作新成功。

新增industry／holder_details／events复用market_activity，valuation的固定字段为close／pe_ttm／pb／pb_mrq／ps_ttm／total_shares；天软财务按报告期／公布日读取，Wind既有60日行情等价门保持。GET resident的active覆盖目录后台任务、区块task、历史非终态及真实Future，未知witness不能作为可部署空闲证明。来源与文件细则见[DataHub](../../research-web-datahub.md#资产目录与结构化区块)和[存储](03-data-files.md#资产目录与按需区块缓存)。

研究仓新增 `GET/POST /api/research/data/warehouse`：读取当前实例安全状态，以及显式保存、初始化、停用；保存不连接数据库，初始化只在已存在的独立数据库建表。服务器租户模式暂拒绝此配置路径，不能用浏览器 owner 自行取得共享仓权限。另增加 `POST /api/research/data/sources/{source_id}/configuration/verify`，当前仅支持 `ext_ths` 的既有 refresh_token 换取 access_token 授权检查，要求显式用户操作头；不查询行情、不轮换 token、不声称数据权限已通过。

研究仓基座扩展既有DataHub业务请求（业务取数路径保持）：`purpose`默认research、`quality`默认strict、`as_of`为带时区且不晚于当前的时点；backtest必须给as_of，allow_stale只允许display。结果新增data_success及白名单provider_metadata（真实execution_attempts、仓版本/命中/持久化及PIT证据）。未知历史返回409/data_pit_unavailable；前台18秒超时返回504/data_query_deadline，原call_id对应任务继续排空至真实终态，不得换ID盲重发。收据可记录warehouse_committed及已提交版本，即使最终查询取消或超时也不声称回滚。


2026-10-22 MCP隔离：仅macOS固定离线Python在新增权限、policy/runtime/安装树/schema复审后条件开放；逐次重验并在受管Seatbelt内执行。Node/npm、其他平台、凭据环境、网络和子进程需求保持受限或失败关闭。解析前字节/连接时限与真实进程回收分别核验，回收未知保留准入栅栏；固定远程及非受管Native维持各自合同。具体包就绪不由Doctor入口存在推断。

2026-10-22 插件新增 /api/research/plugins 固定包/文件/审批/lifecycle/MCP操作、/api/server/plugins 真实cookie角色共享/个人分发与固定owner审批队列，以及 /api/research/internal/plugin-runtime 的 freeze/commit/rollback/unfreeze 私有管理回调。完整Method/Path由architecture-map与API Atlas逐项登记；同源、tenant边界、一次性证明、body上限和错误状态详见[插件合同](../../research-web-plugins.md)。

2026-10-22 `apply-assets-v4`为封闭本机操作员CLI，固定旧5495与PR180产品`9b436613aad9136f4959c992c89dd72fc7354ed5`；无新HTTP方法/路径/字段、DSH或API权限。旧v1/v2/v3及version4 journal保持，产品原接口和API Atlas未变，不重建架构HTML/PNG。产品三CI与v4最终测试/评审/CI/部署分开，只有完整资格及原锁/空闲/保全通过后才允许实际切换。

2026-10-22 `model_provider_upgrade apply-assets-v3`是本机操作员CLI，封闭绑定旧5495和已合并产品a0ff3ae2；无新HTTP方法/路径/请求字段、DSH协议或API权限。原产品6项历史/偏好端点与现有Atlas保持，部署profile不重新生成架构HTML/PNG。最终工具三CI与实际切换/保全独立验收，旧v1/v2恢复、controller/evidence不变；见[部署合同](../../research-web-gateway-upgrade.md#资产观察固定版本联合部署)。

## 资产历史任务与图表偏好

历史任务正文兼容可选ISO日期`as_of`；省略／None沿原观察截止与旧请求行为，不能使旧任务／旧证据失效。同一任务键改变实际as_of仍属于参数冲突。报价的实际交易日晚于旧规范锚点时，可用新as_of创建独立历史版本；已完成全历史须重新生成完整版本，不以新证券recent两年窗口截掉原覆盖，旧版本和输入证据保持不可变。

最后核对：2026-10-22。下列6个新增端点由 `asset_routes.py` 声明，经既有 `/api/research` 前缀挂载；认证身份及账号 Store 隔离保持。任务受理与规范数据发布是两个事实，`202` 不代表历史完整。

| 方法 | 路径 | 合同 |
| --- | --- | --- |
| POST | `/api/research/assets/observations/{observation_id}/history-jobs` | 必需 `Idempotency-Key`，受理202，正文见下文 |
| GET | `/api/research/assets/observations/{observation_id}/history-jobs` | 只读列表 `{items:[job]}` |
| GET | `/api/research/assets/observations/{observation_id}/history-jobs/{job_id}` | 只读单任务与进度 |
| POST | `/api/research/assets/observations/{observation_id}/history-jobs/{job_id}/cancel` | 无正文，202；终态重复取消返回原终态，真实Future结束前仍排空 |
| GET | `/api/research/assets/chart-preferences` | 当前账号的 `{panels,revision}`；默认 `volume,macd` |
| PUT | `/api/research/assets/chart-preferences` | 正文 `{panels:[...]}`，保序、唯一、0至4项，枚举 `volume/macd/kdj/rsi` |

历史任务正文严格为 `{scope:"recent"|"older"|"all", adjustment:"none"|"qfq"|"hfq", source?:"auto"|"tinysoft"|"wind"|"akshare"|"baostock", retry_of?:<UUID>, as_of?:<ISO日期>}`，拒绝额外字段；键为8至128个字母、数字、`_.:-`字符。同观察同键同参数返回原任务，改参数返回409 `history_key_conflict`。已有活动任务或行情刷新时409 `history_busy`；`older` 要求现有规范历史且复权相同。重试只接受同口径、可重试的失败/取消/中断任务，新键显式提交；缓存或因子版本冲突要求重建。保存失败不启动任务。未传source保持旧客户端tinysoft语义；非tinysoft只开放recent/none。auto按现有Broker等价候选降级，固定来源失败不切源；Wind超60自然日只在auto候选准入跳过，不拆块或当作transient。重试冻结source、adjustment与requested_as_of，不能随UI或新报价变化。

公开 job 含 `id/observation_id/state/status/scope/adjustment/source/requested_as_of/created_at/updated_at/progress/coverage/current_dataset/failure_code/failure/retryable/retry_of/request_key`。`state` 与 `status` 相同，非终态为 `queued/running/cancelling/draining`，终态为 `completed/failed/cancelled/interrupted`；`progress` 包含 `chunks_completed/chunks_total/rows`，coverage 区分实际日期、扫描区间、上市日及完整历史边界证明。失败只有安全业务码，公开 dataset 不暴露内部原始行、因子、输入或路径。观察投影附最近 `history_job`。`request_key` 用于核对未知提交，不是认证秘密。

`recent` 取截止前2自然年；`older` 在已扫描最早日向前4年；`all` 从近到远分块至上市日或明确声明的1990-01-01下界。每块Provider限制保持，规范总行数不受5000行的单次Provider上限截断。完整数据与同版本 metadata 原子切换、旧材料兼容和复权失败关闭见[文件合同](03-data-files.md#资产历史与图表偏好存储)及[DataHub](../../research-web-datahub.md#资产历史任务与固定复权)。

既有 `GET /api/research/resident` 的 `active` 同时包含真实 CJPY Future和历史任务非终态，无法读取witness为未知，不伪报false。操作员只在研究/观察/DataHub/历史任务全部明确空闲后允许切换；`cancelled`查询终态不抵消仍运行的Future。

## 财经日历接口

> **2026-12-02 更新**：原 `GET /api/research/market/financial-calendar` 已下线，前端与外部统一调用 `POST /api/research/data/tools/get_economic_calendar/execute`（经 `providers_event_sources.py` 接入 `ext_official_schedule`）。以下为历史参数口径参考：
`GET /api/research/market/financial-calendar` 原走同源账号路由。必填 `view=summary|events`、
`start`、`end`，自然日区间最多 31 天；明细另需 `category=economic|ipo|notify|report|inst`，
子类、市场、机构方向和集合取固定枚举。每日期最多返回 20 行；后续页需同一查询身份和
`snapshot_id` 并收窄到单日。返回 `days`、`sources` 和 `snapshot_id`；覆盖未知时不返回确定的零。
此独立 GET 可对已接入宏观官方源按需取数，其他类别不触发外部采集，不改变原市场 GET 缓存合同。

## 全市场概览接口

> **2026-12-02 更新**：原 `POST /api/research/market/refresh`、`GET/DELETE /api/research/market/refresh/{request_id}`、`GET /api/research/market/quotes`、`GET /api/research/market/quotes/export`、`GET /api/research/market/indices/catalog`、`GET /api/research/market/analysis` 与 `GET /api/research/market/financial-calendar` 已全部下线。当前 `GET /api/research/market` 仅保留为严格只读采集器静默证人，返回 `{"inflight": [...], "market_state": ...}`（不再返回 `sections` 行情数据）；实时行情、板块指数、财经日历与资讯读取统一通过 `POST /api/research/data/tools/{tool_name}/execute` 与 `GET /api/research/data/system/{scope_key}/*`（前端经 `app/research_web/ui/datahub-client.mjs`）调用。以下为历史接口与字段口径留档：

原 `GET /api/research/market` 曾读取各区快照；现已收口为静默证人。原 `POST /market/refresh` 曾接受固定 `sections`（quotes、indices、industry、concept、flows、calendar、members）、行业／概念 `kind`、today／5d／10d `period` 和已登记 `board_id`，202返回独立 `request_id`；同 key 后台合并，`Idempotency-Key`可复用同次请求。原 `GET /market/refresh/{request_id}` 轮询与 `DELETE` 取消均已退役。

原 `GET /market/quotes` 与 `GET /market/quotes/export`（现已退役）曾支持 `snapshot_id`、exchange、board、search、sort、direction、offset、limit（最多200）及完整 CSV 导出，响应保留来源、行情／采集时间、provider_total、pages_fetched、pagination_complete、complete、missing、limitations、stale和本次错误；失败不冒充完整数据。不接收会话ID、凭据、路径或任意上游端点。相关口径仍适用于当前 DataHub `market_snapshot` 工具输出。

报价行 `listing_date` 来自供应商上市日期（无效时为null），summary 的 `upcoming_count` 记录目录内未来上市数量。未来上市不参加有效广度、分布或排行；缺报价仍计入unknown。`complete` 仅证明来源范围和分页，不能证明报价／停牌／涨跌停字段齐全；成交额缺口保持null，不能把页面的unknown或待上市当作零成交。

`model_provider_upgrade apply-assets-v2` 属于显式本机操作员 CLI；新增封闭版本身份不增加或改变公开 HTTP 方法、路径、请求字段、认证边界和 Observation 响应。资产／DataHub 状态只读用于原空闲证明，业务 API 与研究执行链路保持，现有 API 图和索引继续准确。

资产估值与来源摘要仍是浏览器DTO，按当前区块动态统计状态；纯折叠、主题切换只投影已取得数据，进入资产或专题按上述load合同按需取数。原手工create／refresh保留，不沿用此前纯静态迭代“无新端点／取数”的结论。

旧ObservationRequest保留section_sources及section_ranges，旧记录缺省为空映射。AssetBlock现在包括原十块及industry／holder_details／events，来源、实际范围和报告期分别回显；valuation固定请求close／pe_ttm／pb／pb_mrq／ps_ttm／total_shares。业务source／range有效条件、15分钟缓存与新增两条HTTP见本章“资产目录搜索与区块按需加载”；显式来源不隐式回退，Wind原60日等价门保持，财务按各Provider报告合同读取。

本轮部署只调整已有GitHub CI日志读取的有界时限并固定工具摘要，没有增加或更改HTTP路由、方法、身份边界和请求字段；完整checkout/树及三CI条件保留。

## 资产观察区块刷新

`POST /api/research/assets/observations/{observation_id}/blocks/{block}/refresh`保持原Idempotency-Key头和无正文语义，202返回公开观察。目标必须是观察已有的封闭区块（原十块及industry／holder_details／events）；沿保存会话、资产、来源与日期，只以refresh=true重取目标。补缺块用新增load，普通GET观察／列表始终只读，目录search GET的显式后台加载另见上节。

同一观察、同一键和区块返回当前观察，不重复启动取数；同一键改区块、或观察仍有任一区块 `loading` 时返回 `409`。刷新保存失败返回 `503 asset_observation_save_failed` 且不启动查询。刷新中保留旧 dataset，失败/取消/中断同时保留旧快照与新失败码；客户端轮询状态，不把 `202` 或旧数据当作本次成功。键只保存 SHA-256 摘要，不向浏览器返回内部 request、refresh_keys 或 sample。原 `/api/research/intel/*` 旧 Golddata 新闻/公告 GET 接口已下线，现统一经 DataHub `providers_intel.py` 与 `POST /api/research/data/tools/{tool_name}/execute`、`GET /api/research/data/system/{scope_key}/*` 提供服务，不新增独立采集或模型调用。

## 接口与协议约定

本机显式操作员增加 `model_provider_upgrade apply-assets`，只选封闭的资产产品profile；`recover` 从已验证journal恢复对应旧版本。不新增HTTP参数、业务端点或用户可配置的任意旧版/产品SHA。

独立发布仓库身份修补不新增接口或命令参数；未知 origin、目录/inode 变化及目标对象缺失仍通过现有 blocked 通道在停机前返回。

PR168 导航随原 `model_provider_upgrade apply/recover` 交付，没有新增参数或 HTTP 接口；显式操作员仅对固定五个 UI 文件使用独立产品身份，后端查询/交接协议不变。

模型服务商联合部署仅新增本机 `model_provider_upgrade apply/recover --home [--source]` 显式入口，无新 HTTP/DSH 接口。只读 resident/runtime/model-profiles 与 server health 用于真实版本、活动及凭据是否配置核对，不发送模型请求或读出 Key。

无新增CLI参数或HTTP接口；恢复任务工具缺失仍以既有blocked错误返回。优雅等待延长不改变deferred/recovery_required的语义。

操作员apply-ui新增显式--preserve-primary，允许经三段受限差异证明的不同target；默认仍要求primary=target。HTTP身份、管理、退出和研究接口不变。

新增的 stage-primary-ui 属于本机显式操作员模块命令，不新增 HTTP API、浏览器权限或研究工具。网关 apply-ui 的 helper 同 blob 校验由源码与冻结恢复包共同执行。

新增浏览器路由 `#/account` 与管理员专属 `#/settings/users`，旧 `/account` 页面脚本及 `#/settings/account` 兼容到 `/#/account`。HTTP接口保持现有me/users/password/stop/logout；不新增参数、身份来源或后端接口。账号资料仅展示认证用户名/角色，普通用户不请求管理列表。

操作员 CLI 新增 `apply-ui --expected-gateway SHA --primary SHA --target SHA`；primary 必须等于 target，工具 HEAD 必须为最新已验收 master。业务 HTTP 接口不变。停止前不确定返回 deferred；停止后待恢复返回 recovery_required，不能当作部署成功。

不新增HTTP端点。新轮次网页研究receipt增加report_binding_policy；受信report_context按冻结问题可增加body_target，模型不能覆盖。report_plan.analysis使用{{fact:准确已选id或$计算id}}和{{formula:$计算id}}，全标签引用由系统展开；不能手写数值、日期或算式。规范JSON增加system_plan/presentation和可选body_target，audit_attachment指向同版本实际审计JSON；business_calculations新增annual_change/gdp_implicit_deflator。原生格式列表保持HTML/DOCX/PDF，审计附件是独立绑定文件，report_delivery.files及历史归档包含它。旧receipt和默认格式保持读取兼容。

无新HTTP端点。原research_run_script(report_plan)新增可选calculations数组，元素为id/operation/operands/decimal_places，sections可选择$计算id；summary对无工作簿请求可省略。report_context新增Host冻结formats，不接收调用方task/hash/格式覆盖。规范JSON新增business_calculations及可读trace，Host独立重建并核对；report_formats记录所选交付，必需格式仍按冻结要求核对。旧参数和默认三格式兼容。

操作员新增稳定诊断gateway_journal_invalid/oversized；只用于私有升级journal读取或首个信号前预算拒绝，不增加HTTP接口。退休等待未知时仍deferred，不对变化后的PID追加信号。

Mac内核映像核验仅作用于显式网关操作员入口，不新增HTTP端点或修改健康字段。无法读取PID映像或映像不符时，停止前拒绝，不放宽认证或参数匹配。

显式常驻网关的廉价 `GET /api/server/health` 增加 `deployment_fenced` 布尔事实，不启动pair或探测primary。安全更新journal存在时，除该健康端点外全部请求（含GET与login）返回503 server_maintenance；旧cutover语义保留。真实primary验证由操作员入口执行，不把缓存的primary_last_verified当作即时空闲证明。

现有来源 read 回包新增 numeric_observations/numeric_claim_guidance，来自 Host 完整字节；研究 detail 的版本项增加 is_current 和 quality_binding。网页来源 date_evidence/date_status 解释实际发布时间及冲突，未知不按搜索或 URL 补齐。无新端点、模型参数、凭据或执行授权。

原code路径继续保留；report_context仍只在Host合同有效且为字典时提供，不信任模型提交绑定。扩展仅在原工具数据参数内，补查许可由原Host回执管理。

GET session detail 新增 research_report_delivery（status/task_id/version_id/report_content_sha256/quality_status/files/aliases）；research_check_quality 结果的 report_delivery 使用同一Host投影。未绑定返回空files/aliases，accepted还要求当前检查绑定。arithmetic_checks含有界字面表达式、reported/expected/status和section_id；matching只证明该算术，不免除原数字、期间、单位和来源检查。原始消息保留，当前报告链接由UI核对并允许resolver拒绝直接API绕过。无新增端点、凭据或写参数。

research_sources 对 Host 已抓取网页仅返回原 web 身份，不再同时给出 file 上传别名；实际文件列表及下载路径保留。无新增端点或用户字段，错误 provenance 以原 research_source_integrity_failed 拒绝，web 范围和截止日保持原规则。

research_run_script 接受且仅接受 code 或 report_plan 其中一项；report_plan 是有界 JSON，无任意代码、路径、来源身份或评分覆盖字段。既有 private nativeAdmission 仅对合法冻结合同返回 report_context（task_id、contract_sha256、as_of、requirement_ids），浏览器/模型不能提供可信绑定。不增加 HTTP 端点，research_check_quality 与 invalid 下载 409 不变。

新增内部 POST /api/research/internal/data/research-source 接受 {session_id,call_id,operation:list|read,source_id?,search_activities?}；身份和有界已完成搜索活动仅由可信原生插件提供，模型参数只允许 operation/source_id。list 返回真实来源身份，read 返回 source、observation_id、正文前24000字符及 truncated 和实际 inputs 路径。POST 同前缀 /research-source/cancel 只接受 session_id/call_id。两者须实例私有数据 key，浏览器和其他用户不可调用；普通研究 GET 不取正文或触发模型。

质量回执新增 report_content_sha256 指向当前规范 JSON 实际字节；每版本引用 Host 已保存检查 ID，不由调用方写 passed。原有 research_quality、file_state、research_accepted 语义与损坏文件409门保持。

新增select_business_evidence、write_summary_workbook与render_markdown均为原沙箱Python资源函数，不新增API。source_references额外接受完整file:24位十六进制ID的斜杠连接，仍逐项核对Host身份；不接受路径、文件名或未知ID。evidence_section输出统一四列表，重复父来源去重且不修改正文可信状态。

load_business_evidence(task_id,contract_sha256)与source_references(value,Host sources)只是已打包Python资源函数，不增加HTTP/RPC。前者读取本回合便利投影，后者接受规范ID或“规范ID · 准确Host标题 · 定位”，不从文件名/定位猜来源。Host评分不读取投影文件。

HTTP/RPC端点和check请求不变；质量返回evidence_context增加business_observations，包含规范句、metric/period/unit/value、全部source_ids、原文spans/full SHA、算法及作用域摘要。该字段只由Host从实际允许输入产生，不接受报告/工具参数传入。SDK只是格式辅助；numeric_summary仅为独立验收器的显式展示精度，不放宽Host判定，原invalid下载409保持。

calculation_evidence仅是沙箱内报告Python格式helper，不新增HTTP/RPC入口。模型输出仍由原research_check_quality独立校验；伪造观测、悬空数值claim和真实缺口不获passed，原报告下载409规则保持。

HTTP端点不增加。research_check_quality返回有界evidence_context（规范sources及Host独立计算observations）；旧错误身份、伪造数值和谱系缺口仍拒绝。研究回合切换时返回409 research_quality_scope_changed；invalid报告下载仍409 research_report_invalid。

POST /api/research/sessions/{sid}/messages 的必需 Idempotency-Key 由私网网关透传；不提供时仍由后端422拒绝。Cookie、Authorization不转发，内部用户密钥仍由认证网关生成。

不新增HTTP端点。满槽仍返回503 runtime_capacity_exceeded，已驻留用户仍可访问；容量只由管理员私有配置/CLI指定，浏览器不能通过owner或header提高上限。Doctor JSON增加capacity配置事实（additional_instances/total_instances），不认证模型与重型研究容量。

用户实例恢复若原回调端口被占用，返回503 runtime_port_unavailable；不安全或不一致的控制记录为runtime_control_invalid（权限类仍保留runtime_path_unsafe）。不自动改址或驱逐其他实例；匿名健康不触发这些恢复操作。

启动清理未完成时，实例池对普通获取、只读获取和休眠请求返回 `runtime_start_cleanup_pending`（503），运行快照标记 `cleanup_pending`。原失败实例的租户密钥不可用于验证。

附接 primary 的原 /api/research/aihot/ 只读请求沿认证代理送原 backend，避免升级网关时改变其资讯响应合同；新用户共享资讯 API 保持，管理接口仍验 admin。/static 按认证 UUID 选择固定界面版本并 no-store。

常驻附接模式增加匿名 `GET /api/server/health`，廉价返回网关 status/revision/primary_last_verified，后者只是先前验证标记，不表示当前模型可调用；独立 serve 返回 runtime=not_started_by_health。me 增加 primary，users 增加 primary_user_id。primary 停用/停止返回 409 primary_account_protected。切换 journal 存在时业务写操作返回 503 server_maintenance，登录和退出仍可用。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](../../research-web-ai-news.md)。

## 可选服务器账号 API

以下接口只由显式 `rwb server serve` 的独立网关提供，原单用户 Host 不挂载。`/auth` 为登录页、`/account` 为已登录账号页、`/` 为现有研究 UI。所有请求固定精确 Host/origin；写请求要求同源 Origin，无 CORS。HTTPS 登录使用 12 小时 `rwb_session` HttpOnly、Secure、SameSite=Strict Cookie，数据库仅保存令牌哈希。固定架构文档另用同令牌的 `rwb_documentation` Cookie，HttpOnly、Secure、SameSite=Lax、path 限于 `/api/research/documentation/`，使 opaque sandbox 的文档间导航可用；该 Cookie 不被其他路由接受，退出登录时一并删除。

| 方法与路径 | 输入与权限 | 结果 |
| --- | --- | --- |
| `POST /api/server/login` | `{username,password}`，限速 | 设置 Cookie，返回非秘密 `user` |
| `POST /api/server/logout` | 当前 Cookie | 撤销当前登录态并清除 Cookie |
| `GET /api/server/me` | 已登录 | 当前账号的非秘密投影（含 `active_sessions` 活跃会话数） |
| `POST /api/server/me/password` | 已登录，`{current_password,new_password}` | 核验当前密码并更新为新密码（最少 8 字符），撤销当前账号其他会话并保留当前会话 |
| `GET /api/server/me/sessions` | 已登录 | 列出当前账号全部活跃访问终端（`session_id`、`device_label`、`device_type`、`created_at`、`last_seen_at`、`is_current`，不含原始令牌或 UA） |
| `DELETE /api/server/me/sessions/{session_id}` | 已登录（同源 Origin） | 精准撤销当前账号指定非当前访问终端会话；撤销当前终端返回 409，跨账号或不存在返回 404 |
| `POST /api/server/me/sessions/revoke-others` | 已登录 | 撤销当前账号除本次 Cookie 外的所有其他登录会话，返回 `revoked` 与 `active_sessions` |
| `POST /api/server/data-bridge/devices/{client_id}/disconnect` | 已登录（同源 Origin） | 精准断开当前账号指定在线桥接设备，不影响该账号其他在线设备 |
| `GET /api/server/data-bridge/sources` | 已登录 | 统一返回非主用户的全量数据源目录投影（11 个商业数据源 + 52 个内置公开来源，Zero-Server-Secret，不继承管理员状态；离线时仍可浏览目录且商业源全部标为未配置） |
| `GET /api/server/data-bridge/sources/{source_id}/configuration` | 已登录 | 获取指定数据源的脱敏配置与表单结构；在线时通过用户本人桥接读取 `~/.rwb-bridge/connections/<canonical>.json` 脱敏摘要，离线时返回空结构与离线提示，不返回明文密钥 |
| `PUT /api/server/data-bridge/sources/{source_id}/configuration` | 已登录（同源 Origin），`{config,target_client_id?,broadcast?}` | 瞬时转发（`ephemeral_secret=True`）保存商业数据源配置到用户本机受保护存储，服务端不落盘、不入库、不进日志；桥接离线返回 `409 local_data_bridge_offline`，旧客户端返回 `409 bridge_upgrade_required` |
| `DELETE /api/server/data-bridge/sources/{source_id}/configuration` | 已登录（同源 Origin），可选 `client_id` / `broadcast` | 通过用户本人在线桥接删除本机商业数据源配置文件；离线返回 `409 local_data_bridge_offline` |
| `POST /api/server/data-bridge/sources/{source_id}/probe` | 已登录（同源 Origin），可选 `{client_id?,broadcast?}` | 在用户本机桥接执行指定商业/公开数据源实时连通性自检并返回脱敏探测结果；离线返回 `409 local_data_bridge_offline` |
| `GET /api/server/users` | 管理员 | `items` 账号投影 |
| `POST /api/server/users` | 管理员，`{username,password,role?}`，默认 role=user | 201 `user`；无公开注册 |
| `PATCH /api/server/users/{user_id}` | 管理员，`{enabled:boolean}` | 账号投影；停用即时撤销登录并停止受管实例 |
| `POST /api/server/users/{user_id}/password` | 管理员，`{password}` | 撤销该账号全部登录态，研究继续 |
| `POST /api/server/users/{user_id}/stop` | 管理员 | 只停止该账号的受管 pair，释放实例槽 |

请求体拒绝多余字段；密码最少 8 字符，账号 UUID 由服务端生成，最后一个活动管理员不能停用。未登录 401、管理员权限不足 403，失败只返回稳定错误码。除下述共享AI资讯外，`/api/research/**` 和框架嵌入请求按已认证用户绑定固定回环 backend，不接受 owner、上游 URL 或外部内部认证标头；网关剥离浏览器 Cookie/Authorization/代理标头，拒绝 internal、编码路径及上游重定向。后端再验证私有逐实例网关令牌；内部回调仅走既有白名单与独立数据密钥，不对浏览器转发。

`/api/research/aihot/*` 阅读与 `/api/research/ai-news/feeds/{kind}.xml` 六种RSS由网关的共享service直接提供，所有已登录成员可读；`GET /api/research/ai-news/status`、`POST /api/research/ai-news/control`仅admin。control先流式限制64KiB，再重验登录态/admin和页面账号；读取返回前也重验撤销。未知AI路径/方法不落入用户backend；tenant profile连有效实例key也拒绝全部全局AI路径。共享home为server_root/shared，原Node认证不对浏览器暴露，不新增CSRF协议。

页面身份头 `X-RWB-Page-User`、SSE 的 `rwb_user` 只用于拒绝换账号后仍打开的旧页面，不授予用户选择权限；读取可省略，产品写请求必须至少携带一项且所有提供值均匹配当前账号。登录撤销后正在进行的流按一秒间隔重验后停止交付字节；后端研究不因此自动取消。容量满返回 503 `runtime_capacity_exceeded`，不创建队列或驱逐实例。服务器 profile 的禁用接口返回 403 `server_capability_disabled`，官方模型连接限制也在后端执行；网关登录成功不证明模型或研究可用。

新增阅读GET（服务器须登录）：`/api/research/aihot/items/{item_id}`、`/items/{item_id}/original`、`/stories/{story_id}`、`/topics/{slug}?page=1`、`/groups/{fact_id}/reports`，均在相同前缀内。标识/页码严格限定，响应校验身份；专题308仅接受UUID合并目标，由浏览器在本地路由内最多跟进四次，不跟随HTTP跳转。正文以body.content惰性阅读树替代上游HTML。no-store来源清单不缓存。

AI资讯保持 `/api/research/aihot/…` 阅读合同，由Host读取本机原版API，无外站回退。新增 `/api/research/ai-news/status`、`POST /control` 和同源 `/feeds/{kind}.xml`；管理采用有限动作，不提供任意URL/SQL或秘密输入。未配置真实503；内容与日期身份仍严格校验。
来源改版/响应身份不匹配明确502，不以精简数据伪造完整页面。旧三个v1阅读路由仍兼容。
日期/ISO周/月严格验证，404保持404；429/503保留秒数或HTTP-date等待期，超时504，
重定向/格式/大小异常502。JSON解压后2MiB、总期限20秒、最多64份内存LRU、至少60秒TTL，
过期带ETag复验；缓存命中不等待另一端点的网络锁。
图片仅将已返回的固定img-proxy签名路径登记为不透明 `/media/{sha256}`，不接受用户URL；
每次缓存读取重新登记映射。图片无凭据、不跟随重定向，最多4并发、总期限12秒、4MiB及栅格MIME白名单。

FinGPT 的既有 sessions/messages API 可携带 research_mode=quick|deep|agent，旧 research_depth=instant|deep 保持兼容。messages 另接受可选 research_requirements（最多30项，每项4000字符）和 research_as_of（ISO日期）；后续用户要求累积保留。详情新增 research_quality、execution_status、research_accepted 与 research_report_versions，原生状态语义保留。

POST /api/research/internal/data/research-quality 仅接受可信插件私有认证，严格 JSON 为 {session_id,operation:"check"}。调用方不能写通过状态、补查次数或合同；返回状态、缺口和一次补查许可，同任务同报告重放不重复授权。浏览器 GET 不执行补查或模型请求；当前报告完整性无效时输出下载/预览返回409，输入附件仍可读。

正文搜索使用固定 DSH `7ecf564f2e09b829240c5553687223bdd1e2df73` 的显式部分搜索接口：Host 将 RWB 已创建、未删除且符合当前模式的 ID 范围传给原生层，再与原生列表可见范围取交集。响应必须包含完整范围内的 `unavailableSessionCount`；Web 返回 `unavailable_count` 并在零命中时仍提示部分历史未搜索。旧格式源记录保持不变，不授予恢复执行；I/O、损坏及取消仍失败。未升级的旧接口缺少覆盖信息时明确报错，不假称搜索完整。

`GET /api/research/resident` 返回运行中 Host 的 `enabled`、启动时绑定的 `revision`（完整 SHA 或 null）、
`maintenance`、`active`（Host待处理研究/审批/问题/Automation；未知为null）；只读且不访问 GitHub、凭据或模型。保留原 Host/Origin 校验。
显式启用 resident 后，维护期间用户写请求返回 503 `deployment_busy` / Retry-After=5；
已认证 internal callbacks 继续原认证，不被维护栅栏阻塞。默认未启用时行为不变。

POST `/api/research/sessions/search` 使用严格JSON `{query,mode?}` 进行只读原生全文搜索；查询不放入URL，避免出现在正常访问日志。query trim后1–500 UTF-16单元，无NUL/孤立代理；mode可选。通过既有私有 session.search RPC返回最多20项{id,title,mode,snippet}、has_more和source=native_dsh，过滤未知/未成功创建/已删除/模式不符会话；标题缺失或无效时返回“未命名会话”。无原生支持时明确503，不降级伪称正文成功；不提供cursor、角色筛选或命中消息ID。

既有 POST `/api/research/internal/data/automation-action` 的run接受绑定真实任务名/精确ID的有限明确长句及可选版本；没有新增请求字段。旧版本409 automation_version_conflict，含混/否定/条件/引用仍拒绝。Runtime仅保留8个既有Automation稳定拒绝码，继续丢弃message/detail、未知或非法码、非JSON、超过4KiB及重定向响应，不自动重试。

`GET /` 接受用户触发的跨站顶层文档导航（navigate/document/?1，Origin 缺失或同源）。
例外只返回静态应用壳；`/api/research/**`、静态资源和其他路径不继承此入口例外。

`GET /api/research/runtime` 新增只读 `web_access: {mode, origin}`，mode 为 `loopback`
或 `tailscale`；默认 origin 为 null，启用后为操作员指定的精确 HTTPS origin。
Native Doctor 同名投影取运行中 Host，未就绪或旧 Host 无此字段时为 `unknown`/null；
不表示 Serve、远端设备或真实研究已验证。启动配置与安全边界见安装文档及安全清单。

`GET /api/research/hot/periodic/runs/{run_id}/report`下载PG中已保存的一次性Word子执行。
固定run ID沿reader签名分块读取，Host核对完整hash/长度/身份；GET不渲染、不启动研究，
响应带X-Hot-Execution-Id、X-Hot-Content-Hash和X-Hot-Artifact-Hash。

DataHub无可调用来源仍返回400，但稳定error.code为data_source_unavailable；
不等价AKShare查询为data_not_equivalent，旧授权摘要缓存为data_cache_authorization_changed。
Runtime仅传播受限code，不传播错误message/原始上游数据。GET会话活动会把DataHub failed结果
显示为failed，而不是仅凭原生isError=false显示执行成功；原生回合完成和领域数据成功仍分开。

既有 DataHub 查询 API 新增 external_data 能力，参数为 dataset、arguments_json 和 limit；
source=auto 只读取外部总目录，具名查询使用登记端点且禁止自定义目的地址/认证字段。
连接 API 同步四类外部来源凭据，HTTP认证返回 credential_transport_blocked。
会话详情的 assistant 消息可增加 reasoning，活动可增加原生 seq；原有计划、来源、报告字段保留。
写请求前端超时表示结果未确认，不改变 API 幂等键或后台任务的实际状态。

离线真实样本检查无HTTP接口或写操作；只通过显式Node命令读取版本化artifact。页面刷新/模型路由/预算授权合同保持。输出NOT_RUN关系与候选上下文重叠，不把评价状态映射为产品ready。

现有events/correct的change可为type=times，除id/expected外必须同时给occurred/effective nullable严格日期主张；没有新endpoint。Manager核对manual.times、完整dateEvidence及两个值，不匹配保留原UUID。Node稳定time_invalid/time_evidence_invalid拒绝非法日期或未关联/不匹配原文；读取详情携带dateEvidence。

Hot status增加backfill=publisher_next_links、backfillDays及maxPages=3；来源覆盖沿已有raw_page的partial/gap投影。没有新增公开写接口或自定义URL输入。

来源GET新增collection_state、catalog_activation_allowed/code及adapter/catalog_id；status新增sourceControl.catalogActivation权限诊断。字段缺失不能推断ready。POST目录激活新增稳定hot_source_catalog_permission_missing错误，读路径不授予控制权限，旧URI/参数/UUID合同保持。

POST `/api/research/hot/sources/configure`可显式带严格bool useCatalog=true及1–1000字符非空reason，沿同源/user-action/UUID和expectedRevision合同激活固定目录源。旧调用省略新字段保持原参数及重放哈希。reason不能单独提交；缺动作403、非法字段/URL400，旧owner/运营主体冲突拒绝。成功含catalogActivation审计指纹；不增加付费许可。

`/api/research/automations/hot-brief-plans`三个管理aliases不受旧`RESEARCH_AUTOMATIONS_ENABLED`控制，直接使用Hot列表、运行读取、条件配置合同；缺显式动作403、非法输入400、Hot不可用503保持。旧`/automations`与投递接口仍沿原开关拒绝，路径/参数和公开符号未变化。

关注入口为GET /api/research/hot/follows及POST /api/research/hot/follows/configure。周期计划为GET /api/research/hot/brief-plans、GET /api/research/hot/brief-plans/{plan_id}/runs、POST /api/research/hot/brief-plans/configure；Automation路径 /api/research/automations/hot-brief-plans 提供相同list/configure/runs适配。GET只读；POST沿同源、明确动作、64KiB body、严格版本/布尔类型和UUID重放合同。新计划必须停用创建，再显式启用。

新增POST `/api/research/hot/research-runs/{run_id}/execute`，要求同源明确用户动作，
JSON question及md/docx formats；复用准备好的根会话和快照。deliveryKey不可绑定另一问题。
executionStarted为true/false/null，分别表示已受理、确定未提交、证据不明；不以受理证明报告完成。

新增POST `/api/research/internal/data/hot-model`，只接受既有DataHub私有key和owned Runtime。
operation为binding/reserve/dispatch/unknown/cancel/receipt；根session/run/instance/manifest
同时核对Store和PG。请求/返回有界，browser user-action不能授权预算票据。

Hot接口统一在 `/api/research/hot`：status/configuration/channels/events/events/{id}/sources只读，
PUT configuration及POST lifecycle/channels/configure/events/correct/sources/configure为明确操作。
后者要求同源、X-Research-User-Action、JSON <=64KiB；条件配置/纠错有规范UUID。查询字段沿用
受控投影合同，未知字段拒绝。版本/参数冲突409、未授权403、格式400、过大413、服务故障503。
Host桥有界，业务写入未知时返回原UUID；声明来自实际源码清单，不能推导研究交接已实现。

文本验收预算没有新增公开 HTTP API；只通过显式 launcher 控制和内部 Linux Python stdio RPC 读取/扣票。stdin 仅操作与输出上限，不包含 prompt 或 Key；固定错误码区分过期、耗尽、不确定提交。

主线 `research_plan` 保持 turn/seq/status/history_complete/items 字段；与兼容计划投影
共用原生日志折叠。available 才提供已确认条目，incomplete/invalid 不保留绿色旧快照。

会话详情与 SSE snapshot 新增只读计划投影字段：`plan` 为 null 或
`{turn, seq, version, todos:[{content,status}]}`；`plan_history_incomplete` 标记原生日志
缺失/间断，`plan_error` 仅在无法确认计划时存在。`version` 绑定原生回合及日志写入序列，
不提供稳定 item ID。新回合、无 Todo、错误 Todo 不复用旧快照；原生空列表与无计划不同。
计划状态不修改会话终态或 `delivery`，不新增路由、提交操作或正文存储。

模型设置和最小生成沿现有 API；Docker 后端来源投影为 `credential_storage=docker_encrypted`，
Native 为 `system_keychain`。固定 DSH 的 source 是 provider 自定义字符串；不返回 Key。

ETF工程模拟新增以下同源入口；合同见[数据与文件](03-data-files.md#etf-工程模拟与真实准入边界)。
POST须有 `X-Research-User-Action: ?1` 与 `Idempotency-Key`，流式输入≤8MiB，只接受工程标记。
真实准入始终BLOCKED；冲突409、非法合同422、输入预算413、存储失败503。

| Method | 路径 | 源码 |
| --- | --- | --- |
| GET | `/api/research/portfolio-decisions/readiness` | `app/research_web/portfolio_decisions/routes.py` |
| GET | `/api/research/portfolio-decisions/runs` | `app/research_web/portfolio_decisions/routes.py` |
| GET | `/api/research/portfolio-decisions/runs/{run_id}` | `app/research_web/portfolio_decisions/routes.py` |
| POST | `/api/research/portfolio-decisions/runs` | `app/research_web/portfolio_decisions/routes.py` |

资料业务查询对未适配/当前不可用来源分别返回503 `data_capability_not_integrated`/`data_capability_unavailable`；请求字段、来源排序及显式fallback合同不变。研究发送的当前时钟由Host在受理后注入原生prompt，不新增客户端字段、不改变幂等请求摘要。

`GET /api/research/sessions/{sid}/files/{fid}/preview`对Markdown返回`text/plain`供沙箱iframe显示原始字节；同一文件的`download`仍使用原Markdown类型。请求参数、归属/错误契约、CSP与nosniff保持原状，不增加API或转换执行。

Session 详情与原生 snapshot 增量投影工具活动 `seq`、`tool`、`arguments`、`result`，保留旧 `detail` 兼容；参数、结果和错误使用限长脱敏后的显示值。研究型 Automation 执行详情增加 `execution_context={run_id,automation_id,definition_version,trigger,definition_snapshot}`，来源是该执行 Run，不是当前可修改的任务。旧 Skill/Workflow 执行保持原契约。研究型执行续答不接受新的能力、方法、额外工具或不同输出格式；未确认快照失败关闭。没有增加另一套调度或研究接口。

## Claw 项目与日程草稿 API

`claw_routes.py` 提供 `/claw/projects` 列表/创建与 `/{project_id}` 查询/改名/归档，`/sessions/{sid}/project` 显式移组，`/sessions/{sid}/file-references` 显式复制所选同项目文件。
`GET/POST /projects?mode=claw|fingpt` 与 `GET/PATCH /projects/{project_id}?mode=claw|fingpt` 提供相同项目合同，模式参数必填且严格校验；旧 `/claw/projects` 路由保持 Claw 语义。`POST /sessions` 的可选 `project_id` 只接受当前模式的未归档项目；旧请求保持各模式原默认研究空间。移组和显式文件引用从所属会话的 mode 选择项目服务，拒绝跨模式或跨项目引用。

`GET/PATCH /navigation/{mode}` 管理 Claw/FinGPT 独立的置顶及项目排序，返回 `{mode, revision, pinned:[{kind:'session'|'project',id}], project_order:[project_id]}`。初始 revision 为 0；PATCH 必须提交 revision、pinned 与 project_order，拒绝额外字段、类型错误、重复项、其他模式/已删除会话和归档项目。project_order 可为当前有效项目的子集，客户端追加未列出的项目。成功持久化后 revision 加一；版本冲突返回 409 `navigation_changed`，源状态不变。GET 过滤已失效 ID，不写回索引；存储失败恢复原内存状态。导航更新不调用模型或创建执行会话。
会话摘要包含 project_id 与可选 history_warning；Claw 详情包含原生已回答 question_history（仅成功且问答 ID 匹配）、automation_drafts、automation_runs（来源对话的 Run、原生结果、活动、文件）。
`/internal/data/automation-draft` 继续使用现有实例私有认证，拒绝普通浏览器提交；它只生成经 AutomationCreate 校验的锁版本草稿。
`POST /internal/data/automation-action` 受既有私有实例认证，operation 为 list/prepare_update/run；list 可按 automation_id 查任务及最近 20 条 Run 的持久状态、摘要和产物，避免把 queued 当完成；执行会话禁止管理和递归试跑。prepare_update 使用 AutomationUpdate、同任务 ID 与 expected_version，run 额外核验最新真实用户指令。
`/sessions/{sid}/automation-drafts` 查询、`/{draft_id}/confirm?enable=true` 明确创建并启用 research_task，旧目标省略 enable 仍只保存；update 草稿确认接收 AutomationUpdate、`/{draft_id}/dismiss` 取消属于会话；确认可编辑名称、目标描述与日程，不可改换锁定能力或增加外发/MCP权限，且结果默认停用。
新增请求拒绝额外字段；非法归属、归档、失效版本和已取消草稿给出明确错误。API Atlas 由机器清单同步生成。

创建后的启用失败重试仅能启用确认回执绑定的定义版本。Automation 在同一定义事务锁内校验 `expected_version` 后才启用；任务已改版时返回 `automation_version_conflict`（409），保留任务停用和旧确认快照。旧草稿缺少有效 `confirmed_version` / `confirmed_definition` 回执时返回 `draft_confirmation_receipt_invalid`（409），不从当前任务猜测版本。已完成启用的草稿重放不会重新启用用户后来停用的任务；删除重放仍拒绝。

## FinGPT 会话扩展

POST /api/research/sessions 增加 research_depth=instant|deep（缺省 instant）与 source_scope=[datahub,web,uploads]（非空且不重复）；其余 mode/workspace 与旧请求兼容。会话摘要公开同名锁定值；详情/SSE 增加 research_plan、research_sources、research_report。

Prompt.expected_formats 与能力 default_formats 向后兼容接受 pdf。未知模型工具事实的 deep 提交返回 deep_research_tools_unverified；既有技能准入、凭据未知与幂等收据不弱化。内部 skill-preflight 仅在既有响应中拒绝被排除的来源，不新增权限或控制端点。


DSH 0.2.1 升级保持公开 HTTP 合同。内部 `subagent.list` 适配已移除的上游方法：读取权威父会话 `subagentCatalog` 投影，并与实时 `session/list` 的子会话归属、模式和 running 状态交叉核对；输出映射为既有 `kind=child` 与 `activity=running/inactive`，供详情、归属、取消及空闲保护共同消费；缺失或未知状态返回协议失败，不用空列表解除活动保护。空实例默认 `deepseek-flash`，已保存旧模型值继续保留。保存、应用、真实推理仍分别返回事实，不因默认值更新自动调用模型。

Automation 兼容旧目标，新增 research_task 版本定义、weekdays、expected_version 与 Run 快照；本轮 Claw 控制接口见上节。现有运行记录在执行中可返回已保存原生关联；failure_code 可报告 automation_reference_invalid、automation_reference_conflict、automation_reference_persistence_failed 或 native_submission_unconfirmed。关联错误不触发自动研究重试，报告成功仍取原报告校验/产物事实。

macOS 异根私有 Native pair 认证只修复公开 CLI 的后续生命周期准入：已有根的完整不同根
pair 可继续 start/force restart，未知/变化/同根写者仍返回 `runtime_ownership_unknown`。
桥内 hint 不序列化到 CLI/HTTP 响应，不新增参数、配置开关、HTTP 路由或字段；force 不绕过
重检，安装未就绪的首次 Native 切换仍在停止健康 Docker 前拒绝。

内部端口 TypedDict 与显式默认值整理不改变公开参数、返回字段或错误类型；
省略 Web/Runtime 端口仍沿原选择合同，控制与回滚错误码保持。

1A收口：`ModelConfig.api_key`拒绝明显掩码、redacted/hidden占位及空白，错误响应仍固定invalid_request且不回显输入。普通新消息在受理收据/Native prompt之前检查凭据，configured严格为true才继续；缺失为model_credentials_missing，未确认形状为model_credential_state_unavailable。Runtime credential_storage来自受控source映射，未知不猜测为Keychain。

模型页新增 `POST /api/research/runtime/model/test`：用户显式最小生成，通过现有 DSH 会话与最终事件验收，返回 `status`、`selection`、`checked_at`、可选 `session_id/code`；不返回密钥或推理正文。`PUT /runtime/model` 增加互斥的 `clear_api_key`，返回 `configured/applied_to/inference_verified`，保存不代表推理通过。Runtime GET 分开展示已保存、新会话应用、凭据配置、后端类型、提交结果未知及最近测试。
显式 Docker 模型后端的受控来源 `docker-encrypted-file` 投影为
`credential_storage=docker_encrypted_file`；未配置时 configured=false，损坏/拒绝读取时仍为
unknown/unavailable，不能推导真实生成通过。HTTP 不增加取密入口或秘密返回字段。
保存模型的空闲保护读取真实子会话活动，不要求已结束历史的执行模式仍可恢复。内部活动查询仍校验父归属、原生子任务来源与严格布尔 running；历史 unknown 模式不能由此执行，未知活动或正在运行仍拒绝保存。HTTP 请求/响应和凭据边界保持。

macOS Native 模型 bridge 失败时，Runtime GET 保留成功的 Host `connected/health_check_passed`，仅将 `credential_configured` 设为 null、`credential_storage` 设为 unknown、`credential_code` 设为稳定 `model_credential_backend_unavailable`。不回显 Keychain 异常、不把未知当作可用；保存/请求仍沿既有失败关闭与 uncertain 处理。

公开 Native installer auto-start 在同次持锁创建根后完成安装门并启动，不新增 CLI 参数
或 HTTP 字段。check-only/Docker/no-start 不重执行 Native auto-start；已有根未知写者仍拒绝。

公开启动入口在运行账本缺失且监听归属未知时返回 `runtime_ownership_unknown`；Docker
origin commit 失败进入与健康失败相同的归属核验和恢复顺序。

缺运行账本/端点时，显式 --web-port/--runtime-port 也须核验旧默认端口写者；其他 checkout
的 Web/DSH 数据根未知时仍返回 runtime_ownership_unknown，不把换端口作为新的写者权限。

本次启动原错误（例如 web_health_timeout）在失败恢复未获证明时仍为主错误；附加诊断进入
受控日志/异常 recovery_issues，不把恢复失败伪装为新的可重试 bind 错误或新增 HTTP 字段。

内部控制 JSON/URL parser 提取与独立端点/origin helper 不增加 HTTP 路由或响应字段；
DataHub/MCP 原 reader 错误与权限合同保持。公开启动路径现消费端点/origin事务；CLI新增
`--web-port` 和 Native-only `--runtime-port`，HTTP路由、研究协议、业务响应字段不因此增加。

Native/Docker 模式选择、Docker 镜像接受摘要与健康等待均在公开 CLI/安装边界；本轮不增加
HTTP 路由或响应字段。Native `rwb web status --json` 是稳定的安全状态投影，不返回日志路径；
Doctor 仍独立校验 DSH 的 ready、build_verified、commit 和 host_applicable。Docker 的
`status/doctor --json` 也只报告可认证的归属和健康事实，不能把构建或 `--no-start` 当成服务 ready。
DataHub、MCP Registry、MCP Runtime 和 Automation 原有 API 的凭据读写改走按运行模式选择的
后端；服务命名空间、请求/响应与错误边界未因此改变，HTTP 响应仍不包含秘密。

本批没有新增 HTTP 路由。`rwb web doctor [--json]` 是本机 CLI 诊断，现有连接目录继续通过
`GET /api/research/data/connections` 投影天软的依赖、配置、探测和可调用事实；响应仍不含凭据。
本轮仍不新增 HTTP 路由；CLI Doctor JSON 升为 schema 2，保留 `ok` 的安装语义，并增加
`installation_ok`、`product_ready`、`model_ready`、安全化 issues/warnings 和每服务的
state/process/ownership/port/protocol/ready。模型 warning 不改变 Web ready。
`rwb web status` 与 Doctor 即使发现问题也在形成完整投影时退出 0；无 `.venv` 时受限后备入口
只提供诊断。既有 `/api/research/runtime` 与 `/api/research/models` 仅供只读就绪/模型事实核对，
不提交研究消息、不生成内容或泄漏 Provider failure 正文。
未安装环境的顶层 `rwb --help` 现在由后备入口直接输出静态帮助；它不请求任何 HTTP API，
不改变本页路由、响应字段或错误码。
`rwb web start` 现在在任何进程创建前消费 Doctor 的固定安装 issue；失败只改变 CLI 错误精度和
等待时长，不新增 HTTP 字段、路由或状态码，也不会暴露本机路径与凭据。
Doctor 的安全 CLI JSON 在 `dsh.runtime_lock_matches` 报告已验证安装闭包是否等于 Runtime build
lock；不匹配加入 `dsh_runtime_lock_mismatch`。该字段不进入 HTTP API，也不返回文件路径。
`rwb web status` 的轻量导入边界同样不新增 HTTP 路由、字段或状态码；Doctor 需要构建证明时仍执行
完整 DSH 闭包校验，status 仅报告既有进程与健康投影。
安装器新增的 Web import readiness 发生在任何服务启动前，只决定安装能否标记完成，不监听端口、
不运行 lifespan，也不新增或修改 HTTP 响应契约。
全新 Profile 初始化、Windows Git 长路径和跨平台进程管理同样不新增 HTTP 路由；3081 健康通过后
才启动既有 8088 API，启动失败不会暴露半就绪接口。

框架 API 固定登记 Gold 与 Dollar，并按 slug 返回版本化专用快照。解释与深度验证均要求客户端提交当前 `snapshot_revision`；版本漂移返回 409，跨框架会话返回 404，避免混合结论。详细字段与模式边界见 [研究框架](08-research-frameworks.md)。全局 `/artifacts` 只遍历未删除会话；显式查询软删除会话返回 410，恢复后重新可见。

能力工作区的 Method 复用现有能力接口，没有新增路由。`#/skills` 以
`kind=skill|tool|workflow|method|data` 作为五个主分区，
`view=library|mine|plans|connections|market` 只表示类型内二级视图；这些都是纯前端路由参数，继续读取
本页已有的 capabilities、tools、data catalog、data connections 与 report-workflows 接口。
旧 kind 深链保持兼容，无 kind 的 plans/connections 分别归一到 Workflow/Tool；`market` 只在 Tool
分区有效。Phase 2A 已增加功能开关保护的只读 MCP Registry API；Phase 2B 增加安装预览、
不可变安装记录、健康探测、Runtime 启停、OAuth、会话授权、资源/提示读取、高风险审批及 DSH
私有工具代理。Phase 2C 增加通用 Automation、运行查询/重试、报告日程显式迁移与投递渠道接口。

本轮跨平台修复不新增或修改 HTTP 路由。Windows 上的 Runtime 认证读取、DataHub 快照接口和会话文件下载在进入既有响应契约前执行规范路径、重解析点、普通文件及打开前后身份校验；Profile junction containment 与 PowerShell PID 探针只修复 3081 生命周期，不改变响应 schema。失败继续返回既有安全错误，不暴露本机路径或文件内容。waterfall/cancel 的空或非字符串标识在协议边界统一返回 `protocol_error`。
MCP staging、安装 payload、清单与确认令牌目录的 Windows mode 修正发生在服务装配和安装预览
边界，不改变请求或响应 schema；目录类型、符号链接和重解析点仍关闭失败，POSIX 私有权限检查
保持不变。
本地 PyPI 执行器在精简环境缺少 pip 时可使用已安装的 uv 完成同一份离线计划；这是 Host 内部实现
选择，不新增 API 字段、错误码或安装能力，也不改变浏览器确认摘要。

路由由源码声明、架构清单与 OpenAPI 双向核对；唯一操作数由生成检查更新，不以手写计数替代。`report_workflow_routes.py` 提供具体报告 Workflow 的资源、版本、Provider 探测、运行、重试、交付和日程接口；`mcp_registry/routes.py` 提供只读目录、同步与外部 Publisher 交接；`mcp_runtime/routes.py` 提供功能开关保护的安装、运行、授权和 Host 代理契约；`automation/routes.py` 提供任务、Run、迁移和渠道契约；`operations.py` 只聚合真实运行证据。目录与消息使用当前原生能力版本契约；API 不是旧 `/api/research-runs`。

| Method | 路径 | 源码 |
|---|---|---|
| GET | `/api/research/capabilities?kind=method` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/mcp/registries` | `app/research_web/mcp_registry/routes.py` |
| POST | `/api/research/mcp/registries` | `app/research_web/mcp_registry/routes.py` |
| GET | `/api/research/mcp/registries/{registry_id}` | `app/research_web/mcp_registry/routes.py` |
| PATCH | `/api/research/mcp/registries/{registry_id}` | `app/research_web/mcp_registry/routes.py` |
| DELETE | `/api/research/mcp/registries/{registry_id}` | `app/research_web/mcp_registry/routes.py` |
| POST | `/api/research/mcp/registries/{registry_id}/sync` | `app/research_web/mcp_registry/routes.py` |
| GET | `/api/research/mcp/servers` | `app/research_web/mcp_registry/routes.py` |
| GET | `/api/research/mcp/servers/{registry_id}/{server_name:path}/versions/{version}` | `app/research_web/mcp_registry/routes.py` |
| POST | `/api/research/mcp/publisher/preview` | `app/research_web/mcp_registry/routes.py` |
| POST | `/api/research/mcp/publisher/validate` | `app/research_web/mcp_registry/routes.py` |
| GET / POST | `/api/research/mcp/installations` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/installations/preview` | `app/research_web/mcp_runtime/routes.py` |
| GET / PATCH / DELETE | `/api/research/mcp/installations/{installation_id}` | `app/research_web/mcp_runtime/routes.py` |
| GET | `/api/research/mcp/installations/{installation_id}/status` | `app/research_web/mcp_runtime/routes.py` |
| GET | `/api/research/mcp/installations/{installation_id}/capabilities` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/installations/{installation_id}/probe` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/installations/{installation_id}/enable` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/installations/{installation_id}/disable` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/installations/{installation_id}/update` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/installations/{installation_id}/oauth/start` | `app/research_web/mcp_runtime/routes.py` |
| GET | `/api/research/mcp/oauth/callback` | `app/research_web/mcp_runtime/routes.py` |
| GET | `/api/research/mcp/approvals` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/approvals/{approval_id}/approve` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/mcp/approvals/{approval_id}/deny` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/sessions/{session_id}/mcp-authorizations` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/sessions/{session_id}/mcp/resources/read` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/sessions/{session_id}/mcp/prompts/get` | `app/research_web/mcp_runtime/routes.py` |
| POST | `/api/research/internal/mcp/tools/call` | `app/research_web/mcp_runtime/routes.py` |
| GET | `/api/research/automations` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automations` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automations/migrations/report-schedules/preview` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automations/migrations/report-schedules/apply` | `app/research_web/automation/routes.py` |
| GET | `/api/research/automations/{automation_id}` | `app/research_web/automation/routes.py` |
| PATCH | `/api/research/automations/{automation_id}` | `app/research_web/automation/routes.py` |
| DELETE | `/api/research/automations/{automation_id}` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automations/{automation_id}/enable` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automations/{automation_id}/disable` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automations/{automation_id}/run` | `app/research_web/automation/routes.py` |
| GET | `/api/research/automation-runs` | `app/research_web/automation/routes.py` |
| POST | `/api/research/automation-runs/{run_id}/retry` | `app/research_web/automation/routes.py` |
| GET | `/api/research/delivery-channels` | `app/research_web/automation/routes.py` |
| PUT | `/api/research/delivery-channels` | `app/research_web/automation/routes.py` |
| GET | `/api/research/runtime` | `app/research_web/main.py` |
| GET | `/api/research/runtime/tabbit` | `app/research_web/main.py` |
| PUT | `/api/research/runtime/tabbit` | `app/research_web/main.py` |
| GET | `/api/research/models` | `app/research_web/main.py` |
| GET | `/api/research/model-profiles` | `app/research_web/main.py` |
| POST | `/api/research/model-profiles` | `app/research_web/main.py` |
| PUT | `/api/research/model-profiles/{identity}` | `app/research_web/main.py` |
| POST | `/api/research/model-profiles/{identity}/activate` | `app/research_web/main.py` |
| DELETE | `/api/research/model-profiles/{identity}` | `app/research_web/main.py` |
| PUT | `/api/research/runtime/model` | `app/research_web/main.py` |
| POST | `/api/research/runtime/model/test` | `app/research_web/main.py` |
| GET | `/api/research/workspaces` | `app/research_web/main.py` |
| GET | `/api/research/sessions` | `app/research_web/main.py` |
| POST | `/api/research/sessions` | `app/research_web/main.py` |
| GET | `/api/research/sessions/{sid}` | `app/research_web/main.py` |
| PATCH | `/api/research/sessions/{sid}` | `app/research_web/main.py` |
| DELETE | `/api/research/sessions/{sid}` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/restore` | `app/research_web/main.py` |
| DELETE | `/api/research/sessions/{sid}/permanent` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/messages` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/tabbit-access` | `app/research_web/main.py` |
| GET | `/api/research/sessions/{sid}/tabbit-tabs` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/cancel` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/approvals/{aid}` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/questions/{qid}` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/upgrade` | `app/research_web/main.py` |
| GET | `/api/research/sessions/{sid}/events` | `app/research_web/main.py` |
| POST | `/api/research/sessions/{sid}/uploads` | `app/research_web/main.py`；Office附件含docx/xlsx/pptx，保留原会话归属与30MB限制，上传不执行Office |
| POST | `/api/research/sessions/{session_id}/document-operations` | `app/research_web/report_routes.py`；显式format/operation/mode，输入file_id、修改expected_sha256，文件执行复用报告sandbox；原生业务尚未接通时返回unavailable，禁止静默回退 |
| POST | `/api/research/internal/data/document-operation` | `app/research_web/report_routes.py`；Runtime有限文档工具，沿既有实例私有鉴权，可信会话绑定，不接收宿主路径 |
| GET | `/api/research/sessions/{sid}/files` | `app/research_web/main.py` |
| GET | `/api/research/sessions/{sid}/files/{fid}/{action}` | `app/research_web/main.py` |
| GET | `/api/research/skills` | `app/research_web/main.py` |
| GET | `/` | `app/research_web/main.py` |
| POST | `/api/research/data/queries` | `app/research_web/workbench.py` |
| GET | `/api/research/data/queries` | `app/research_web/workbench.py` |
| GET | `/api/research/data/queries/{query_id}` | `app/research_web/workbench.py` |
| POST | `/api/research/handoffs` | `app/research_web/workbench.py` |
| GET | `/api/research/artifacts` | `app/research_web/workbench.py` |
| GET | `/api/research/assets/observations` | `app/research_web/asset_routes.py` |
| POST | `/api/research/assets/observations` | `app/research_web/asset_routes.py` |
| GET | `/api/research/assets/observations/{observation_id}` | `app/research_web/asset_routes.py` |
| POST | `/api/research/assets/observations/{observation_id}/blocks/{block}/refresh` | `app/research_web/asset_routes.py` |
| GET | `/api/research/watchlists` | `app/research_web/asset_routes.py` |
| POST | `/api/research/watchlists` | `app/research_web/asset_routes.py` |
| PUT | `/api/research/watchlists/order` | `app/research_web/asset_routes.py` |
| PATCH | `/api/research/watchlists/{watchlist_id}` | `app/research_web/asset_routes.py` |
| DELETE | `/api/research/watchlists/{watchlist_id}` | `app/research_web/asset_routes.py` |
| POST | `/api/research/watchlists/{watchlist_id}/items` | `app/research_web/asset_routes.py` |
| PUT | `/api/research/watchlists/{watchlist_id}/items/order` | `app/research_web/asset_routes.py` |
| DELETE | `/api/research/watchlists/{watchlist_id}/items/{asset}` | `app/research_web/asset_routes.py` |
| POST | `/api/research/watchlists/{watchlist_id}/imports/preview` | `app/research_web/asset_routes.py` |
| POST | `/api/research/watchlists/{watchlist_id}/imports/{import_id}/confirm` | `app/research_web/asset_routes.py` |
| GET | `/api/research/asset-notes` | `app/research_web/asset_routes.py` |
| POST | `/api/research/asset-notes` | `app/research_web/asset_routes.py` |
| PATCH | `/api/research/asset-notes/{note_id}` | `app/research_web/asset_routes.py` |
| GET | `/api/research/asset-alerts` | `app/research_web/asset_routes.py` |
| POST | `/api/research/asset-alerts` | `app/research_web/asset_routes.py` |
| PATCH | `/api/research/asset-alerts/{alert_id}` | `app/research_web/asset_routes.py` |
| GET | `/api/research/asset-notifications` | `app/research_web/asset_routes.py` |
| GET | `/api/research/assets/pit-insights` | `app/research_web/asset_routes.py` |
| GET | `/api/research/operations/summary` | `app/research_web/operations.py` |
| GET | `/api/research/operations/usage` | `app/research_web/operations.py` |
| GET | `/api/research/operations/tools` | `app/research_web/operations.py` |
| GET | `/api/research/operations/datahub` | `app/research_web/operations.py` |
| GET | `/api/research/operations/services` | `app/research_web/operations.py` |
| GET | `/api/research/operations/storage` | `app/research_web/operations.py`（支持 `include_items`、`min_log_age_hours`） |
| POST | `/api/research/operations/storage/cleanup` | `app/research_web/operations.py`（白名单按 `categories` / `item_ids` / `scope` 清理） |
| GET | `/api/research/local-integrations` | `app/research_web/local_integrations/routes.py` |
| POST | `/api/research/local-integrations/probes` | `app/research_web/local_integrations/routes.py` |
| GET | `/api/research/local-integrations/probes/{probe_id}` | `app/research_web/local_integrations/routes.py` |
| POST | `/api/research/local-integrations/verifications` | `app/research_web/local_integrations/routes.py` |
| GET | `/api/research/local-integrations/verifications/{verification_id}` | `app/research_web/local_integrations/routes.py` |
| GET | `/api/research/data/catalog` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/data/capabilities/{capability_id}` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/data/sources/{source_id}` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/data/connections` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/data/connections/migration-preview` | `app/research_web/datahub/routes.py` |
| POST | `/api/research/data/connections/migrations` | `app/research_web/datahub/routes.py` |
| GET / PUT / DELETE | `/api/research/data/sources/{source_id}/configuration` | `app/research_web/datahub/routes.py` |
| POST | `/api/research/data/sources/{source_id}/probes` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/data/probes/{probe_id}` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/sessions/{sid}/datasets` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/sessions/{sid}/datasets/{did}` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/sessions/{sid}/datasets/{did}/rows` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/sessions/{sid}/datasets/{did}/files/{name}` | `app/research_web/datahub/routes.py` |
| POST | `/api/research/internal/data/business-query` | `app/research_web/datahub/routes.py` |
| POST | `/api/research/internal/data/cancel` | `app/research_web/datahub/routes.py` |
| GET | `/api/research/capabilities` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/tools` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/workflows` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/import` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/creation-sessions` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/from-artifact` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/capabilities/{cid}` | `app/research_web/capabilities/routes.py` |
| PATCH | `/api/research/capabilities/{cid}/draft` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/{cid}/copy` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/{cid}/check` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/{cid}/publish` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/{cid}/disable` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/{cid}/enable` | `app/research_web/capabilities/routes.py` |
| POST | `/api/research/capabilities/{cid}/rollback` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/capabilities/{cid}/versions` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/capabilities/{cid}/versions/{version}/export` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/capabilities/{cid}/versions/{version}` | `app/research_web/capabilities/routes.py` |
| GET | `/api/research/report-runs/editor/periods` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/editor` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/editor/{name}` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/editor/{name}/versions/{revision}` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-runs/{run_id}/editor/{name}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/editor/{name}/office` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/editor/submit` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/editor/{name}/agent` | `app/research_web/report_workflow_routes.py` |
| DELETE | `/api/research/report-runs/{run_id}/agent-tasks/{task_id}` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/editor/agent-tasks` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/agent-result` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-templates` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-templates/extract` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-templates` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-templates/{template_id}` | `app/research_web/report_workflow_routes.py` |
| DELETE | `/api/research/report-templates/{template_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-templates/{template_id}/apply` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-templates/{template_id}/bindings` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-templates/{template_id}/smart-update` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/smart-update/apply-item` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-style-rules` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-style-rules` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-style-rules/{rule_id}` | `app/research_web/report_workflow_routes.py` |
| DELETE | `/api/research/report-style-rules/{rule_id}` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/orchestration` | `app/research_web/report_workflow_routes.py` |
| PUT | `/api/research/report-workflows/{workflow_id}/orchestration` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/collaborations` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/collaborations` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-runs/{run_id}/collaborations/{collab_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/save-as-workflow` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/production-control` | `app/research_web/report_workflow_routes.py` |
| PUT | `/api/research/report-workflows/{workflow_id}/production-control` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/signals` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/recovery/diagnose` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/budget` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/usage` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/quality-policy` | `app/research_web/report_workflow_routes.py` |
| PUT | `/api/research/report-workflows/{workflow_id}/quality-policy` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/quality-check` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/review-pack` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/quality-issues/{issue_id}/resolve` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/annotations` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-runs/{run_id}/annotations/{annotation_id}` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/access-policy` | `app/research_web/report_workflow_routes.py` |
| PUT | `/api/research/report-workflows/{workflow_id}/access-policy` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/collaboration` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/shares` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/shares/{grant_id}/revoke` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/access-check` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/chapters` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/conflicts` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/conflicts/{conflict_id}/merge` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/knowledge-policy` | `app/research_web/report_workflow_routes.py` |
| PUT | `/api/research/report-workflows/{workflow_id}/knowledge-policy` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/knowledge-ingest` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-library/search` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-viewpoints` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-viewpoints/trace` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-viewpoints/{viewpoint_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-viewpoints/{viewpoint_id}/verify` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/delivery-plans` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/delivery-plans` | `app/research_web/report_workflow_routes.py` |
| DELETE | `/api/research/report-workflows/{workflow_id}/delivery-plans/{plan_id}` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/deliveries` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/deliveries/execute` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/deliveries/{delivery_id}/retry-failed` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/editor/open` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-agents` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-agents` | `app/research_web/report_workflow_routes.py` |
| DELETE | `/api/research/report-agents/{agent_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-agents/default` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-agents/{agent_id}/probe` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/agent-execute` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/agent-jobs` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-agent-jobs/{job_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-agent-jobs/{job_id}/cancel` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-agent-jobs/{job_id}/apply` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/editor/{filename}/preview-status` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/editor/{filename}/preview-render` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/editor/{filename}/preview.pdf` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/editor/{filename}/preview-pages/{page_no}` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/providers` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/providers/{provider_id}/probe` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/migrations` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/weekly-production/prepare` | `app/research_web/report_workflow_routes.py` |
| PATCH | `/api/research/report-workflows/{workflow_id}/draft` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/copy` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/resources` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/versions` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/versions` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/versions/{version}/publish` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/versions/{version}/rollback` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/versions/{version}/preflight` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/versions/{version}/resources` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/versions/{version}/resources/{resource_path:path}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/disable` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/runs` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-workflows/{workflow_id}/runs` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-workflows/{workflow_id}/schedule` | `app/research_web/report_workflow_routes.py` |
| PUT | `/api/research/report-workflows/{workflow_id}/schedule` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/cancel` | `app/research_web/report_workflow_routes.py` |
| POST | `/api/research/report-runs/{run_id}/retry` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/refresh-manifests` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-runs/{run_id}/delivery` | `app/research_web/report_workflow_routes.py` |
| GET | `/api/research/report-projects` | `app/research_web/report_routes.py` |
| POST | `/api/research/report-projects` | `app/research_web/report_routes.py` |
| GET | `/api/research/report-projects/{project_id}` | `app/research_web/report_routes.py` |
| PATCH | `/api/research/report-projects/{project_id}` | `app/research_web/report_routes.py` |
| POST | `/api/research/report-projects/{project_id}/files` | `app/research_web/report_routes.py` |
| GET | `/api/research/report-projects/{project_id}/versions` | `app/research_web/report_routes.py` |
| POST | `/api/research/report-projects/{project_id}/versions` | `app/research_web/report_routes.py` |
| POST | `/api/research/report-projects/{project_id}/rollback` | `app/research_web/report_routes.py` |
| GET | `/api/research/report-projects/{project_id}/runs` | `app/research_web/report_routes.py` |
| POST | `/api/research/report-projects/{project_id}/runs` | `app/research_web/report_routes.py` |
| GET | `/api/research/report-projects/{project_id}/schedule` | `app/research_web/report_routes.py` |
| PUT | `/api/research/report-projects/{project_id}/schedule` | `app/research_web/report_routes.py` |
| GET | `/api/research/report-projects/{project_id}/artifacts` | `app/research_web/report_routes.py` |
| GET | `/api/research/report-projects/{project_id}/artifacts/{artifact_id}` | `app/research_web/report_routes.py` |
| GET | `/api/research/documentation/{name}` | `app/research_web/documentation.py` |

资产观察指数页复用 `GET/POST /api/research/data/queries`，`section=indexes` 独立保存查询。最新报价提交 `index_data` 与 `dataset=quotes`。不复权日 K 提交 `market_bars`、`source=akshare`、`asset_type=index`、`frequency=daily`、`adjustment=none` 和指定起止日期。预览通过现有账号权限下的 dataset rows 入口读取冻结记录。

## 约束与错误

- 消息提交使用 `Idempotency-Key`；受理返回 202，不是执行或交付成功。受理未知时不自动重试。
- Tabbit `web_fetch` 接管依赖浏览器自动化；多实例必须选择 16 位实例 ID。会话授权后才可读取候选，消息最多引用 8 个不重复且同实例的标签页，并要求 `tabbit_live_confirmed=true`。发送前重新验证可用性；claim、提取、释放或 token 生成任一步失败均不提交消息。
- Tabbit 配置 JSON 固定使用 UTF-8；Windows 原子替换只在临时文件句柄关闭后执行。清理异常不得覆盖原始保存错误，接口继续返回既有稳定错误契约。
- 会话、附件、文件、数据集必须属于产品索引中的当前会话；模型参数不能选择任意宿主路径。
- `GET /sessions` 默认只返回正常会话，`view=deleted|all` 显式读取墓碑；软删除写入 30 天可恢复窗口，恢复不触碰 DSH。永久删除和到期清理先调用 DSH `session.delete(cascade=true)`，确认根 ID 位于 `deletedSessionIds` 后才清理本产品目录与索引；运行中或删除已开始的会话拒绝恢复。服务启动与每 6 小时的在线保留期任务都会重试过期墓碑。
- `GET /data/catalog` 与详情接口只读取静态目录；`POST /data/sources/{id}/probes` 才检测一个指定来源，使用 `Idempotency-Key` 去重。探测结果只返回安全化错误码和耗时，不返回凭据或上游正文。
- `GET /data/connections` 汇总 22 个来源的配置、检测、适配和可调用状态；通用 configuration 接口只回传非秘密字段与 `secret_configured`。旧环境迁移必须先预览、再携带明确来源与二次确认执行，任一步失败均补偿恢复配置、凭据和 `.env`。
- `GET /local-integrations` 返回本机集成的安全四维状态；`POST /local-integrations/probes` 要求 `Idempotency-Key` 并返回 202 与独立任务 ID，查询接口只返回安全化状态或错误。服务端只允许一个真实探测执行，使用固定字段与安全操作路由白名单，并对无副作用检测设置时限；超时结果不会落盘。v0 探测不启动软件，不返回命中路径、注册表值、命令参数或环境变量。
- `GET /integrations/status?scope=all|data|local` 返回统一五阶段状态和五类汇总；`POST /integrations/probe-batches` 创建启动或手动全量探测，`GET /integrations/probe-batches/{id}` 返回批次进度，`PUT /integrations/{id}/auto-probe-consent` 管理收费、登录或厂商来源的自动探测授权。活动 scope 去重；公共来源最多并发 4，厂商来源串行。原数据源和本机单项接口继续作为兼容层。
- `POST /local-integrations/verifications` 仅接受 Excel、Word、PowerPoint 与 Wind Excel 白名单目标并要求 `Idempotency-Key`；查询接口返回安全化进度与结果。Office 验证只操作服务生成的临时文件；Wind 只在独占空白工作簿执行最小厂商公式并把二维码安全验证映射为待授权。PowerPoint 不要求 `python-pptx`；Workbook 阶段 timeout 显式受 180 秒总预算减 10 秒协调余量约束，进程及超时清理由服务端绑定本轮真实所有权，既有用户 Excel 不得成为清理目标。
- 本机验证结果只有在上下文指纹一致且尚未到达 TTL 截止时才参与 `callable` 投影；TTL 为 `0` 时立即失效。
- 研究取数只使用 `internal/data/business-query`，接受稳定业务能力、白名单来源 ID 和能力限定参数；旧产品前缀工具及其平行查询接口已经移除。浏览器不能直接调用 internal 入口。
- 资产与主题查询和交接均使用 `Idempotency-Key` 并经过串行准入。前端业务入口重分组不改变这些 HTTP API、历史 section 值或持久化格式。交接在创建目标会话前验证请求中的数据集归属，并限制页面上下文为 64 KiB；查询受理或 DSH 回合结束均不等于报告交付完成。
- 报告 Workflow API 管理具体报告版本包；运行只允许已启用且有当前版本的项目。`weekly-production/prepare`仅为`huaan-etf-weekly`准备未发布的新合同版本，重验主管理员归属，不运行模型、不发布或启用日程；其他workflow返回明确拒绝。详情新增`weekly_production`安全摘要，包含策略、待发布版本、owner/Provider状态、最近运行及停用的默认周五15:30日程。Run分别保留执行、交付、质量、定稿与绑定状态；启用新合同日程须当前版本真实手动运行已定稿。来源配置、路径、厂商表达式和凭据不由该接口接收。`report-projects`是迁移期兼容接口，没有独立产品导航或第二引擎。完整合同见[华安周报](../../research-web-etf-weekly-production.md)。
- operations 接口只返回安全化聚合。`summary` 是页面首选的一次性聚合，同一请求对每个会话的 DSH 历史只读取一次；服务进程状态还会核对状态指纹、项目/数据根与实际 PID 命令签名。分项接口保留给精确读取和测试。没有 usage 或价格时返回未知/未配置，不伪造零和费用。
- 结构错误返回明确 4xx；DSH 协议/连接故障不回退演示。服务端日志不输出密钥。
- MCP Registry 路由在 `RESEARCH_MCP_REGISTRY_ENABLED` 关闭时返回 404。同步固定官方 `/v0.1` 与不透明游标，失败只返回带 `stale` 的最后成功缓存；身份三元组不跨 Registry 合并。认证 Registry 必须使用 HTTPS，无认证 HTTP 仅限精确 loopback，OAuth 端点始终使用 HTTPS。服务器 API 返回有界 Unicode plain text；包记录分别返回 `package_type_supported` 与 `immutable_reference`，不返回 `supported/installable` 或 Stage 2A 可安装承诺。Publisher 两个接口只返回规范 JSON、摘要、完整 argv 和 `executed:false`，从不启动 CLI。
- MCP Runtime 路由在 `RESEARCH_MCP_RUNTIME_ENABLED` 关闭时返回 404。安装必须先生成绑定完整摘要的短期确认令牌；本地目标只接受固定版本、逐制品哈希、直接 argv、最小环境和安全解包，远程目标只接受 HTTPS 或显式 loopback。安装、探测、启用与授权分离；每次调用重核安装版本、工具名、schema 哈希、风险分级和会话快照。无人值守只允许任务显式锁定且标记为可无人值守的只读工具；高风险调用必须完成一次性人工审批。内部工具代理只接受私有 loopback 控制密钥，不向浏览器公开。
- Automation 路由在 `RESEARCH_AUTOMATIONS_ENABLED` 关闭时返回 404。任务保存服务端解析的目标版本与内容 SHA；启动只补最近一次遗漏，重叠、版本漂移和中断均写入独立 Run。研究失败不自动重试，投递失败按固定退避独立重试且不改研究状态。渠道秘密只进入当前模式的凭据后端；报告日程迁移必须显式预览、逐项选择并原子应用。
- SSE 为 `snapshot`、`runtime_error` 和心跳；重连通过原生日志恢复。取消和审批复用真实原生 RPC。
- 输出格式和独立交付状态见 [数据与文件](03-data-files.md)。文件下载与 HTML 预览不是任意静态仓库服务。

本清单与 `architecture-map.json` 同步维护。检查接口路径存在不能替代请求/响应契约测试。

Windows 专项作业实际启动 `127.0.0.1:8088`，读取 `/local-integrations` 并完成一次幂等探测轮询。该验证覆盖服务初始化与接口生命周期，不新增 API，也不将未安装厂商软件的 runner 投影为可调用。服务启动使用与生产相同的私有目录校验和 DSH 认证控制文件读取器；CI 占位元数据不表示 DSH 或厂商服务在线。

Phase 2A/2B/2C 路由现在在未设置环境变量时默认启用；显式 `RESEARCH_MCP_REGISTRY_ENABLED=0`、`RESEARCH_MCP_RUNTIME_ENABLED=0` 或 `RESEARCH_AUTOMATIONS_ENABLED=0` 时，既有 404/禁用契约保持不变。接口路径和 schema 未变化。

2026-09-11 的格式基线维护未新增或修改任何 HTTP 路由、请求字段、响应字段或错误码。

启动器项目根与 Node ABI 固定只影响 3081/8088 进程装配；不新增 HTTP 路由，也不改变任何框架、Artifacts 或研究会话契约。

2026-09-14 消息请求增加可选 `method_ids`（最多三个）；能力条目元数据增加 `method_policy`，
会话详情增加解析后的 `methods`、`method_trace` 及可选 `method_trace_incomplete`。方法冲突、超限、
排除或版本不可用在原生提交前返回结构化 409；方法本身不能作为 `capability_id` 运行。现有端点路径
和幂等键语义不变。

## 2026-09-23 稳定性变更回执

本轮未新增或修改 HTTP 路由、请求字段、响应字段或错误码。`rwb web restart` 在 CLI 内通过已认证
DSH `session/list` 判断活动会话；目录聚合在服务内部执行一次 `session.list` 和全部合格父作用域
`subagent.list`，50 个父会话的扇出并发上限为 8。仅已创建、存储为 `running`、原生父会话和全部子
会话均空闲的陈旧行才追加 `detail()` 恢复；恢复同样不超过 8、保留目录顺序，并在异常或取消时取消并
等待剩余任务。未创建、原生运行或子会话运行的行不恢复。各浏览器目录独立维护 pending count
与 generation，逐资源 settled 且 latest request wins；只有 runtime pending/settled failure 会分别
投影为 UI/Composer/submit 的可见 connecting/offline。这些均为既有响应上的客户端语义，不形成新
API 或 Automation 契约。

## 2026-09-28 Windows 停止回执

本轮未新增或修改 HTTP 路由、请求/响应字段或错误码。变化仅在 `rwb web stop` 的 Windows 受管进程
实现：非强制终止失败后允许进入既有强制升级；归属不明或强制失败仍返回 CLI 错误。

## 设置闭环阶段3：当前能力范围

新增内部POST /api/research/internal/data/skill-preflight，复用X-Research-Data-Key、专属Runtime及所属会话边界，body仅含session_id、可选native_name/tool_name和确认加载标记loaded；响应仅为范围，不返回凭据。capabilities列表/详情附readiness；会话详情与受理回执附capability_readiness。预检只读，确认加载才记录固定版本。


## 单一兼容模型连接请求合同（1B实施中）

ModelConfig 对原 deepseek-official 固定端点保持限制。新增的 openai-compatible 请求合同只识别 openai-completions、显式 base_url/model 和 credential_mode；URL 拒绝 userinfo、query、fragment、非HTTP协议及控制字符。HTTP和无Key模式仅接受本机loopback，无Key模式拒绝任何Key输入/清除请求，有Key模式留空表示保留。

这是请求验证，不证明Runtime已安装适配器或能推理。服务和页面现已接通单一兼容连接；固定DSH扩展与独立系统ref已完成合成合同；页面/API保存与合成冷重启恢复已验证，还须真实新增模型和当前代码CI后才完整验收，禁止只宽松Provider字符串求成功。


内部GET model-connection复用现有实例私有DataHub鉴权，只返回五项已验证非秘密连接事实及可选公共revision；拒绝凭据字段和含认证信息URL，未知事务拒绝投影，绝不返回秘密。元数据查询不持有 mutation lock，避免本机模型查找回调死锁。适配器对连接/系统ref读取前后比对公共配置版本，并在真正发送前重检，配置变更不会把新Key发送到旧地址。


兼容连接PUT沿原串行事务和活动父/子任务门，专用系统ref及uncertain/cleared状态独立于官方服务。任意配置/凭据保存或清除更新公共revision；换地址不继承旧Key，旧会话绑定地址/协议/认证方式，变化后下一提交拒绝改投。无Key模式credential_required=false、credential_configured=null、storage=not_required，不冒充已存Key或已生成。Runtime应用还绑定当前connection revision与Runtime实例。

Doctor 的 capability 字段表示安全实现边界，validated=false 不替代平台回执；缺安全读取 primitive 的架构路由返回 501 documentation_platform_unsupported，不开放其他文件路径。

## 本机状态及Office自动验证

GET `/api/research/local-integrations`附带`integration_status`，其中`scope=local`、`generated_at`、`local_revision`与本次明细同快照；GET或POST发现probe不触发真实操作。协调器新增unverified/stale/not_detected/not_applicable分类，Excel桥保留事实但不重复计数。现有auto-probe-consent接口仅扩展`local:excel_app`、`local:word_app`、`local:powerpoint_app`，写入仍要求精确同源与用户动作头。Office开启请求在既有批次消费，厂商不包含在内；API与证据期限细节见[协调器](09-integration-coordinator.md)。

## 资讯雷达只读 API（已下线，统一迁入 DataHub）

> **2026-12-02 更新**：原 `app/research_web/intel_routes.py` 及全部 `/api/research/intel/*` 路由已删除，现统一由 DataHub `providers_intel.py` 与 `POST /api/research/data/tools/{tool_name}/execute`、`GET /api/research/data/system/{scope_key}/*` 服务；原 `discovery` 路由也已改为调用 `DataHub.query_system("discovery", "get_intel_feed", ...)`。以下为历史路由对照：
原 `/api/research/intel` 仅支持 GET，返回解包后的上游 `data` 对象或列表：

| 本地路径 | 上游路径 | 参数 |
| --- | --- | --- |
| `/overview` | `/intelligence` | impact=all/medium_high/high，view 固定 compact |
| `/story-focus`、`/breakfast-focus` | `/intelligence/story-focus`、`/intelligence/breakfast-focus` | 无 |
| `/events/{event_id}` | `/intelligence/events/{event_id}` | ID 为 1–160 位字母数字下划线/连字符 |
| `/reports` | `/report-records` | limit 1–50，默认 20；offset 0–100000 |
| `/reports/{report_id}` | `/report-records/{report_id}` | 同上 ID 校验 |
| `/radar` | `/radar` | 无 |
| `/wsc` | `/wsc/live` | cursor 最多 256 字符 |
| `/social` | `/social/accounts` | 无 |
| `/news`、`/announcements` | `/news`、`/announcements` | code 必须为六位数字 |

参数不合法返回 422；上游内容不存在返回 404；连接、状态、格式异常返回 502；超时返回 504。错误响应 `detail` 包含固定 `code/message`，不暴露上游正文。无任意 URL、POST、模型调用或采集触发入口。事件概率不提供数据接口。


## 研究情报统一入口 · 2026-10-12

主导航统一为“研究情报”，本地热点与事件在 `#/intel/hot`，现有外部8栏目仍在 `#/intel/*`。旧 `#/workbench/hot` 链接保留视图/事件参数后转入本地页。两类页面共用栏目导航、主题与Host；本地版本证据和Golddata外部只读数据保持身份与覆盖来源区分，外部读取不写Hot、领取任务或调用模型。Hot未启用时，外部栏目与设置继续可用。

恢复的DOCX切片通过 `GET /api/research/hot/briefs/{brief_id}/docx?version=<固定版本>` 从签名/哈希核对的冻结输入生成并保留私有产物，复用报告DOCX生成器；导出不创建会话、不调用模型、不外发。该路径尚需完整产品/恢复验收，局部测试不代表研究闭环完成。


`POST /api/research/hot/research/handoffs`要求同源、显式动作和有界JSON，字段为runId/requestId/briefId/正version/materialIds(1–20)/targetMode(fingpt|claw)。相同固定请求准备同一目标会话和快照，返回snapshot_ready与研究草稿；不提交付费研究。`GET /api/research/hot/research/runs/{run_id}`只读映射与真实状态，不创建或执行任务。未知会话创建与未知研究执行分别保留状态。


2026-10-13续跑：新增Native管理CLI model-amend-tokens（scope、max-tokens、daily-max-tokens、authorize-paid、reason、可复用request-id），通过既有私有stdin管理进程；不新增浏览器付费管理API。

## 历史子会话模式兼容 · 2026-10-13

GET会话列表及父详情不因已验证活动的历史子mode=unknown整体返回503。父详情沿用subagents的status/error字段显示运行中或历史不可用；真实活动/归属未知仍返回协议错误，响应schema不增加字段。

## 框架展示元数据 · 2026-10-14

框架目录 item 和 data 响应中的 framework 附加 display：kind 为 native-embed 或 static-embed，url 为本站 /frameworks-embed/{slug}/，imported_at 为资产导入日期，bot_enabled 表示本站框架 Bot 是否接入。Gold／Dollar 的定义字段与 snapshot 保持原合同；该附加对象不参与快照 revision。九个静态看板 Bot API 返回 409 framework_bot_unavailable，不发起 DSH 会话。

会话列表/详情已有status枚举继续使用waiting_input：原生未决提问（包括映射父会话的子研究提问）优先显示待答，原生仍运行不把待答伪装为转圈执行中。无需读取每个会话详情，问题解除后恢复真实执行状态；已读完成圈为本浏览器显示偏好，不增加写API。

旧网页记录只有as_of值、没有可追溯出版meta/header证据时，当前只读投影保守返回unknown；有正文header但与旧日期冲突时同样保留unknown。旧索引和原文不回写，此状态不能被当成来源已核验；新读取会保存实际出版证据，未来发布日期继续触发原截止日门。

原交付层与报告格式器共用同一task_id的冻结required_formats；显式UI/能力选择优先，deep无选择时才从用户明确格式文本取默认。上下文和Host投影均读取Store中的同一回执，拒绝错任务和未知格式，不能由模型或传入的交付投影减项。

### 模型连接管理 API

GET /model-profiles 返回 items/active_id；每项只含 id/name/provider/model/base_url/protocol/credential_mode、active、credential_required/configured 及 uncertain，无 Key 或物理 credential_ref。POST/PUT 使用原 ModelConfig 字段加 name；Key 可省略保留，但新地址不能继承旧端点凭据。POST /{identity}/activate 从服务端已保存配置激活，禁止客户端携带新的连接参数。DELETE 只归档，无自动凭据删除；被会话/日程引用或当前协议路由拒绝归档。运行/未知活动拒绝修改，凭据写入回执未知保留 durable uncertain。旧 PUT /runtime/model 保持字段和返回契约，同步当前 profile。服务器邀请制仍只允许 DeepSeek 官方，不能通过新路径添加/激活任意兼容上游。


2026-10-23 插件原生审核：expected仅接受manifest/artifacts/schemas三项或再加sandbox四项；未知键失败关闭，实际值仍与当前不可变原生快照逐项核对。此修复保留远程三项兼容，避免受管离线Python的合法四项指纹被旧HTTP模型误拒绝。

2026-10-23 既有内部`POST /api/research/internal/data/business-query`的BusinessQuery新增可选typed `required_semantics: "cn_stock_daily_cny_share_v1" | null`，默认null保持旧请求指纹；仅market_bars/规范沪深stock/daily/none合法，其他组合输入422。它由Host规范历史设置，不成为Runtime/DSH普通数据工具的可传业务参数。新job公开投影及canonical metadata记录required_semantics，retry冻结原值，缺字段旧job保null；manifest和缓存指纹绑定合同，旧原生数据不能冒充已证明价格单位的规范数据。无新HTTP端点或SQL迁移。

## 全市场终端v2 API

旧GET市场缓存、POST刷新／任务查询取消、行情筛选导出保持。POST刷新新增可选`index_set=core-v1|terminal-v2`，默认core-v1兼容旧12；终端请求terminal-v2独立缓存24指数。

| 方法 | 路径（/api/research/market） | 合同 |
|---|---|---|
| GET | /indices/catalog | 本地固定版本目录、分组、身份及默认置顶，不采集 |
| GET | /analysis?horizon=intraday|swing|allocation | 缓存六维特征、分项、风格、来源、历史及验证缺口；正式total_score/allocation无有效证据时为null |
| GET | /portfolios/readiness | 金元只读接入条件及未接通原因，不接收凭据 |
| GET | /portfolios | 本账号已确认快照、受日期／陈旧门约束的估值，金元接入待确认 |
| POST | /portfolios/preview | 256KiB有界manual/csv输入；as_of为上海日期，currency/cash/holdings及可选cost、risk_profile；返回账号确认令牌 |
| POST | /portfolios | 显式confirmation_token保存已预览快照，不接收任意持仓替换正文 |

预览最多500行，asset/quantity或asset/quantity/cost CSV列；风险字段risk_tolerance、equity_min/max、single_name_max、sector_max使用0—1比例。预览票据15分钟，存储有界。无正式预测有效性证据时不输出综合择时分、配置区间或个人调整金额；HTTP客户端参数不能开启。所有GET不创建文件或访问上游，POST沿原维护准入与账号根隔离。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](../../research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

2026-10-23：资产行情数值采用A股红涨绿跌，开高低收各自对真实前收比较；涨跌额/幅按正负着色，零、无效及缺失基准保持中性。沿原主题红/绿变量，只给数值上色；历史十字线、日周月与局部报价刷新同步，计算和冻结数据不变。


2026-10-23：现有GET/PUT /api/research/assets/chart-preferences兼容原panels与chip_settings；可选favorites/indicator_settings仅接受封闭ID与有界数值，额外键/NaN/Infinity/布尔/字符串拒绝，周期顺序验证。账号沿原认证Store；无新HTTP或任意查询入口。

## 2026-10-23：既有BusinessQuery的明确来源范围

不新增HTTP端点。financials的`statements=["income_statement"]`选择新浪来源限定利润表，`periods`最多8；公告日只有日期精度且历史版本未知，as_of/backtest拒绝。factor_macro的`source=bea_archive`只接受`series=us_real_gdp_qoq_saar,start_date=end_date=2024-06-30`；先非历史首捕获，再在`2024-07-25T12:30Z <= as_of < 2024-09-26T04:00Z`读取官方发布版本，历史refresh或miss不会转实时取数。正式截止选择仍通过当前来源和仓库授权；该有限例外不开放通用native正式PIT。详见[DataHub](../../research-web-datahub.md)。


2026-10-23：新增apply-assets-v7仅是本机受管CLI分派；不增加HTTP接口、账号权限、公开服务或任意目标覆盖入口。

## 2026-10-23：BaoStock盈利能力来源

沿既有BusinessQuery入口使用financials/source=baostock、statements=[profitability]、periods单个2017年起季度末。auto仅选择该数据集，不能换成Sina income_statement或财务摘要。拒as_of/backtest；日期精度pubDate不是精确历史可得时刻。保存与显示allow_stale读仓仍检查当前授权，严格最新研究重新取数，旧显式冻结可读。

## 2026-10-23：长期研究档案与机会预警

新增账户绑定域 `/api/research/dossiers`，包含档案、记录修订、时间线、证据／成果关联、冻结 handoff、signals、scan 与 tracking；写入沿用 expected_revision／幂等键，争用返回409，客户端不能提交 owner、源 hash、披露日期或质量通过声明。handoff 返回 `auto_send:false`，仅实际 Prompt 的 `dossier_handoff_id` 绑定研究；受管插件固定凭据／评估动作保持独立审批。完整字段见[档案 API](../../research-web-dossiers-ui.md#ui-接口合同)与[候选动作](../../research-web-seek-alpha.md#个人凭据)，本段不替代主任务生成的 API inventory。

## 华安 ETF Excel 生产来源

本次无新 HTTP 路由；原华安策略新增显式 data_source=wind_excel，旧 wind_client_api 保留。Excel schedule enable 明确拒绝，旧持久化计划停止执行。私有 collector 仅消费 Host 锁定资源和归属，浏览器/模型不能提交认证材料；API Atlas 路由清单不变。
schema4 来源合同将本期伦敦金历史的单点补查作为独立版本资源绑定，Host 从原 EDB、WSD 和 TDAYS
重放，不增加通用补数接口或改变原始行情。普通租户、旧合同与定时权限保持原边界。


今日发现组合固定Native部署复用既有v4操作员、BirthFence与全账号索引/档案/模型保全，新增closed profile及同一idle内离线零后台任务门；不改变本模块既有运行节点、HTTP/数据schema、Docker/平台执行职责或DSH质量判据。新mode每次首次/恢复均拒绝启用自动化/周报日程、活动或未知执行，不通过启动账号后端取得空闲证明。Mac本机、操作员CI与实际切换/认证页面分别取证，Windows/Linux产品状态保持未执行；详见research-web-gateway-upgrade.md的今日发现组合固定部署。

档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。

2026-10-23：资产周/月读数与副图入口修复不新增HTTP；仍复用原观察、历史分页和封闭图表偏好API。单一＋只是原目录入口合并，关闭副图保留既有账号隔离保存合同。


2026-10-24：新增GET /api/research/discovery/association?feed_id&news_id&event_id&horizon，在当前认证用户的同feed范围内逐个核对归档报道精确URL；不接任意URL/正文、不创建会话/计划。feed新增news/events/freshness的独立有界投影，原七字段Prepare与独立execute/save/enable接口保持，详见今日发现合同。

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。

右键区间统计没有新增HTTP接口或供应商查询。更多菜单的日期入口、右键坐标及浮窗操作均在现有页面处理；复用当前观察历史快照，身份/版本变化清除旧选区。认证、分页、历史任务和冻结交接API保持兼容。

## 2026-10-28：T3组合包集成边界

新增真实声明：POST /api/research/internal/data/pack-completion（私有supervisor完成桥，pack/owned-method严格变体）；GET /api/research/source-selections/sessions/{session_id}（安全metadata）；POST /api/research/source-selections/preview（零创建预览）；POST /api/research/source-selections/freeze（摘要重验、幂等发布/交接）；POST /api/research/scenarios/{scenario_id}/prepare（只读准备）。全部登记architecture-map并生成Atlas；CLS变体复用原business-query，不另算API。

## 专业协作接入边界（2026-10-28）

新增四个专业协作HTTP入口与私有账号账本，Host校验DAG和预算；现有Host→私有桥→唯一DSH结构保持，新增接口在API清单及Atlas逐项登记。

service.send新增显式specialist分支，模型调度仍由DSH执行；Automation保留原独立准入和日程，不自动开启协作或追加模型调用。

既有研究preset增加受控插件，继续使用原生continuable子会话和settlement；不改固定DSH、不创建进程或第二loop，原Native/Docker双进程边界保持。

固定specialist-control回调加入已有租户callback名单，沿账号独立Host/Store/DSH与私有密钥；普通用户不能伪造原生终态，网关和账号根隔离拓扑保持。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

仅服务模式下 `GET /api/research/runtime` 返回 `execution_mode=external`、`connected=false`、`owned_runtime=false`。只有已核对的资料、市场和快照读取入口开放。会协调执行状态的旧 GET 与原研究写入均返回 403 `embedded_research_disabled`；账号内 WeKnora 绑定、批准、检索、读取及冻结沿原权限检查。

仅服务网关可预登记 WeKnora 专用 OAuth 回调。既有授权、令牌和工具路径延用同一协议。

私网 HTTPS 的 WeKnora OAuth 跨站导航仅允许预登记回调及其登录页，随后沿同源授权与 MCP 读取接口。

既有会话接口在 AlphaDesk 启用时附带 `execution_engine` 和 `qa_events`。原普通 FinGPT 会话 API 返回 410。静态资源经本机 `GET /static/qa-dist/{name:path}` 缺包回执和私网 `GET /static/qa-dist/{name}` 检查。

### 壳层前端静态资源接口（2026-11-30，M1）

本机 Host（`app/research_web/main.py`）与私网多用户网关（`app/research_web/multiuser/gateway.py`）在 `/static` 挂载之前注册白名单路由 `GET /static/shell-dist/{name:path}`，每次请求动态校验 `shell_assets_root` 并拒绝符号链接与非普通文件，仅允许读取 `shell.js`、`shell.css`、`THIRD_PARTY_LICENSES.md` 与 `build.json`（均受 `'self'` CSP 与 `nosniff` 约束）。`/static` 与 `/server-static` 静态挂载同步拦截归一化后指向 `shell-dist` 的路径返回 `404 not_found`；非白名单或路径穿越请求返回 `404 not_found`，构建清单缺失或校验失败返回 `503 shell_assets_unavailable`；私网网关按 `primary_user_id` 区分主用户与普通用户资源根。

2026-11-26 列表键盘导航去重：`list-keynav.mjs` 统一了「Home/End 跳到两端、方向键步进并回卷」规则，能力类型 tab 与 MCP 子视图 tab 已迁移。各自原有的边缘语义（未知值钉在 0 的行为）保持不变，方向键、Home、End 的落点与原实现逐项等价。

2026-11-26 列表键盘导航收尾：资产搜索下拉的垂直导航与发现抽屉的 Tab 焦点陷阱改为调用共享工具（`list-keynav.mjs`、`focus-trap.mjs`），键位落点与原实现逐项等价，本模块的业务逻辑、数据与接口未变。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 2 边界复核 -->
2026-11-30 DataHub Phase 2 仅在既有 Wind 七域业务工具 `get_economic_series` 扩展声明式宏观序列路由表，新增 `us_dff`/`us_dgs10`/`us_cpi`/`us_unrate` 复用既有 `ext_fred` 官方公开 CSV 入口与冻结快照链；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase2-macro.md`。

<!-- 2026-11-30 DataHub Phase 3 边界复核 -->
2026-11-30 DataHub Phase 3 在 `get_stock_kline` / `get_stock_financials` 接入显式 `.US` 美股（路由至既有 `openbb` 适配器），并在 `rwb.data.configured` 下从 `tools/list` 收口隐藏旧 raw 取数入口 `rwb_datahub_query` 与 `rwb_datahub_business_query`；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase3-openbb-convergence.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

<!-- 2026-12-03 Phase 1 统一 DataHub API 与 OpenAPI 454/433 对齐 -->
2026-12-03 `GET /api/research/data/tools`、`GET /api/research/data/tools/{tool_name}`、`POST /api/research/data/tools/{tool_name}/execute`、`GET /api/research/data/system/{scope_key}/datasets/{did}/files/{name}` 与 `GET /api/research/data/system/{scope_key}/{did}/export`、`local_store` 3 条路由（`/api/research/data/local-store/{status,datasets/{dataset_id}/gaps,sync}`）及 UI Phase 2 路由统一归入 OpenAPI 快照，总计 **454 个操作**、**433 个参数说明**（9 个已登记命名 `$ref` 2xx 响应结构，445 个未登记）；`workbench.py` 与 `datahub/routes.py` 改为直接从 `datahub/task_contracts.py` 导入契约。

## WorkDisk 本地存储控制接口（2026-12-02）

| 方法 | 路径 | 合同 |
| --- | --- | --- |
| GET | `/api/research/data/local-store/status` | 返回脱敏 WorkDisk 就绪状态、数据集汇总、水位线、最近同步与占用；`service_only` 拒绝 |
| GET | `/api/research/data/local-store/datasets/{dataset_id}/gaps` | 查询开放缺口（支持 `symbol`、`limit`）；`service_only` 拒绝 |
| POST | `/api/research/data/local-store/sync` | 要求 `X-Research-User-Action: ?1` 与 `<= 16 KiB` 严格 JSON，执行受限增量同步；`service_only` 拒绝 |

`GET /api/research/resident` 的 `observations` 新增 `local_data_sync` 活动观测字段。详细接口与 CLI 说明见 [WorkDisk 本地存储合同](../../research-web-local-data-store.md)。

<!-- 2026-12-03 UI Phase 2 设置工作台后端 API 闭环 -->
2026-12-03 新增及扩展 7 项设置与状态管理 HTTP 契约（均已同步登记至 `architecture-map.json`、`api_parameter_docs.py` 与 API Atlas）：

| 方法 | 路径 | 合同与门控 |
| --- | --- | --- |
| `DELETE` | `/api/research/delivery-channels/{channel_id}` | `automation/routes.py`：沿用租户隔离；被自动化引用返回 `409 delivery_channel_in_use`，缺/坏 keyring 密钥容错不阻断删除；支持可选 `Idempotency-Key`（格式错误 `400`、键冲突 `409`、重放 `200`、不存在 `404`） |
| `POST` | `/api/research/delivery-channels/{channel_id}/test` | `automation/routes.py`：要求 `X-Research-User-Action: ?1`（`403 delivery_channel_test_not_admitted`）、可选 `Idempotency-Key`、5 次/60s 滑窗限流（`429`）、DNS-rebinding-safe SSRF IP 固定（`422`）及脱敏外发错误（`502`，零 URL/密钥回显） |
| `GET` | `/api/research/appearance` | `main.py`：返回当前账号 `AppearanceStateDoc`（`preferences` 7 项枚举、`customized`、`updated_at`）；多用户模式经 `/api/research/{path:path}` 代理按账号自动隔离 |
| `PUT` | `/api/research/appearance` | `main.py`：严格 `AppearanceUpdate`（`extra="forbid", strict=True`，拒绝显式 `null`），支持 `reset: true` 重置默认值并更新 `updated_at` |
| `POST` | `/api/research/data/sources/{source_id}/configuration/verify` | `datahub/routes.py`：扩展支持 `ext_ths` 与 `ext_finance_mcp`（需 `X-Research-User-Action: ?1`）；`ext_finance_mcp` 仅执行有界 MCP 握手与工具列表探活，不下载业务数据、不轮换密钥 |
| `POST` | `/api/research/runtime/refresh` | `main.py`：加入 `tenant_policy._BLOCKED`（租户 `403`），要求 `X-Research-User-Action: ?1`（`403 runtime_refresh_not_admitted`）；仅执行进程内连接/目录/本机集成与模型摘要刷新，不启停进程或触碰 `3081/8088` |
| `POST` | `/api/server/discovery-tracking/control` | `multiuser/gateway.py`（位于通配代理尾块之前）：仅 `admin(request)` + `X-Research-User-Action: ?1`，严格校验 `action=refresh_status\|pause\|resume`；对 `primary_user_id` 执行 `pause`/`resume` 返回 `409 resident_discovery_protected`，对托管非主账号安全更新受控状态 |

详见 `.ai/reports/2026-12-03-research-web-ui-phase2.md`。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：核对 DataHub HTTP `/tools/{tool_name}/execute` 与入站 `/mcp` 路由同步支持 9 域 63 业务工具与 3 个混合发现元工具，未破坏既有接口。**
> **2026-12-06（设置中心全 11 页重构）：`/api/research/model-profiles` 及 `model_profile_registry.py` 允许带 API Key 的远端 `http://` OpenAI 兼容服务端点，未变更请求/响应结构。**
> **2026-12-07（单源探测状态同步）：`POST /api/research/data/sources/{source_id}/probes` 完成后自动同步更新 `GET /api/research/integrations/status` 对应数据源条目，未新增或修改 HTTP 路径与字段契约。**
> **2026-12-08（情报中心 4 页只读聚合端点）：新增 `GET /api/research/hot/insights`（`hot_routes.py`）、`GET /api/research/discovery/research-docs` 与 `GET /api/research/discovery/research-docs/detail`（`discovery/routes.py`）、`GET /api/research/events/calendar-feed`（`event_timeline/routes.py`），均为零模型调用只读聚合端点并已登记至 `architecture-map.json`。**
> **2026-12-10（实时资讯与热点洞察买方终端升级）：新增 `GET /api/research/discovery/opinions`（`discovery/routes.py`）、`GET /api/research/hot/insights/{theme_id}/enrich`、`GET/POST /api/research/hot/tracked`、`DELETE /api/research/hot/tracked/{theme_id}` 及 `GET /api/research/hot/aihot/{summary,digest,story/{story_id}}`（`hot_routes.py`），已全部登记至 `architecture-map.json`；均为零模型调用直读/轻量追踪端点，远端 `aihot.news` 适配器按 10 分钟 TTL 缓存并在故障时优雅降级。**
> **2026-12-11（多租户网关纵深安全防护）：新增公开 `GET /robots.txt`（返回 `User-agent: * / Disallow: /`），并在 `multiuser/security.py` + `gateway.py` 集成受信任代理真实 IP 解析、登录/PAT 防爆破与渐进锁定、扫描器与爬虫拦截、分级令牌桶限流、内部高频取数审计及 `X-Frame-Options` / `X-Robots-Tag` / `Permissions-Policy` 安全响应头。**
> **2026-12-11（情报中心与深度研报检索升级 PR 2）：新增 `GET /api/research/discovery/opinions/detail`、`GET /api/research/discovery/research-docs/pdf/preview`、`POST /api/research/discovery/research-docs/docqa`、`GET /api/research/discovery/research-charts`、`GET /api/research/discovery/research-charts/image` 与 `GET /api/research/discovery/research-charts/excel`（`discovery/routes.py`），并已登记至 `architecture-map.json`。**
> **2026-12-11（固定报告工作台与外部 Harness 编排 PR 3）：新增 `GET /api/research/report-workflows/due`、`POST /quick-create`、`PUT /order`、`PATCH /{workflow_id}/rename`、`DELETE /{workflow_id}`、`GET /{workflow_id}/brief`、`POST /{workflow_id}/{dispatch,claim}` 及 `/api/research/report-runs/{run_id}/{brief,status,artifacts,artifacts/ingest,artifacts/{filename},artifacts/{filename}/preview,review}` 共 15 条端点（`report_workflow_routes.py`），并已全部登记至 `architecture-map.json` 与 `api-reference.json`（492 操作）。**


> **2026-12-11-r2（前端 DataHub 规范工具对齐）：将 `asset-datahub.mjs`、`asset-news.mjs`、`market.mjs` 中残留的 10 个已收敛旧工具名迁移至 `task_contracts.TASKS` 47 个现役规范工具名，并在 `test_mcp_task_contracts.py` 新增前后端工具名合同校验。**
> **2026-12-13（统一财经日历书签与自定义事件端点）：新增 `POST /api/research/events/calendar-bookmarks/toggle`、`POST /api/research/events/calendar-custom` 与 `DELETE /api/research/events/calendar-custom/{event_id}`（`event_timeline/routes.py`），并将多源日历抓取适配模块 `calendar_sources.py` 归入 `event-research` 架构分组。**

> **2026-12-13（V2 Track D M5+M6）：复用既有 `GET /api/research/assets/pit-insights` 端点透出 `meta_regime_schedule` 与 `veto_gate` 字段，`/mcp/harness` 新增 2 个只读 PIT 工具（`rwb_pit_dynamic_frameworks`、`rwb_pit_quant_factors`）；不新增 FastAPI HTTP 路由，REST API 操作总数与 `api-reference.json` 契约保持兼容。**

> **2026-12-14（V3 Track C：RWB Web 投研指挥舱）：新增独立路由模块 `app/research_web/pit_cockpit_routes.py`（零 `research_engine` 导入、纯标准库 `sqlite3 mode=ro` 只读与 POSIX `fcntl.flock` + WorkDisk APFS UUID 写锁）并挂载至 `main.py`，提供 7 条 `/api/research/pit-cockpit/*` 端点：`GET /overview`、`GET /factors`、`GET /industries`、`GET /journal`、`POST /journal`、`PATCH /journal/{entry_id}` 与 `DELETE /journal/{entry_id}`；全部写端点强制校验 `X-Research-User-Action: ?1`（缺头 `403 explicit_user_action_required`、无库 `503 pit_lake_not_found`、缺条目 `404 journal_entry_not_found`），读端点在无本地湖时降级返回 HTTP 200 `{available: false, reason: "pit_lake_not_found"}`。已同步登记至 `architecture-map.json` 与 `api-reference.json`。**

> **2026-12-16（主账号与通知渠道测试接口 507 配额豁免）：`multiuser/gateway.py` 豁免宿主主账号 `primary_user_id` 的 500 MiB 普通租户写配额门禁，并将非写入单段路径 `POST /api/research/delivery-channels/{channel_id}/test` 纳入 `_is_quota_gated_proxy_request` 豁免清单；非主租户的写入请求仍严格执行 `507 storage_quota_exceeded`。**

> **2026-12-17（统一数据源配置与 Zero-Server-Secret 本机桥接路由）：新增 `GET /api/server/data-bridge/sources`、`GET/PUT/DELETE /api/server/data-bridge/sources/{source_id}/configuration` 与 `POST /api/server/data-bridge/sources/{source_id}/probe`（`multiuser/gateway.py` + `multiuser/data_bridge.py` + `scripts/rwb_data_bridge.py` v2.5.0）。非主用户与管理员共用同一套数据源目录投影与操作流，商业数据源凭据仅在网关内存瞬时转发并立刻清零（`ephemeral_secret=True`），写入用户本机 `~/.rwb-bridge/connections/<canonical>.json` 受保护存储；离线写/删/测源一律 fail-closed 返回 `409 local_data_bridge_offline`。**

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"沿用既有 multiuser 网关与 LocalDataBridgeHub 内存长轮询通道新增 5 条 /api/server/data-bridge/sources* 路由及本机受保护配置命令，不新增独立进程、数据库表或服务端秘密存储，系统架构图拓扑保持不变。","diagrams":[]} -->

F5 与 F9 优先展示报价返回的 `provider`。该字段缺失或为空时，读取日线的 `provider`，两者都缺失时省略行情来源行。

> **2026-12-21（Logic OS Phase 1）：新增独立域包 `app/research_web/logic/` 并在 `main.py` 挂载 22 条 `/api/research/logic/*` 端点（今日裁决 `pulse`、主线 `themes`、标的 `entities`、七维共振 `PUT .../resonance`、法证体检 `POST .../forensic-scan`、命题冲突 `claims`、投料拆解 `intake/{analyze,commit,harness-apply}`、信源 `sources`、硬事件 `events`），全部写端点强制核验 `X-Research-User-Action: ?1`；`GET /api/research/assets/pit-insights` 末尾调用 `research.logic.enrich_pit_insights` 填充 `wiki_era_slot` 并合并主观七维修订。**

> **2026-12-21（Logic OS Phase 2）：在 `app/research_web/logic/routes.py` 扩展 6 条端点（`GET /api/research/logic/radar`、`POST /api/research/logic/radar/refresh`、`GET/POST /api/research/logic/cockpit-links`、`POST /api/research/logic/attribution/recompute`、`POST /api/research/logic/handoff/report-draft`，写接口均强制核验 `X-Research-User-Action: ?1`）；`GET /api/research/pit-cockpit/journal` 在挂载 `app.state.research.logic` 时附带 `logic_link`/`logic_alert`/`beta_alpha`，孤立实例保持原有响应不变。**

> **2026-12-21（策略模块 Phase 1A）：在 `app/research_web/pit_cockpit_routes.py` 纯标准库 `sqlite3 (mode=ro)` 边界内新增 3 条只读端点（`GET /api/research/pit-cockpit/patterns`、`GET /api/research/pit-cockpit/vetoes`、`GET /api/research/pit-cockpit/veto-check`），并无损增强 `/overview`（宏观 9 序列脉冲、Barra CNE6 风格脉冲、宽基趋势分与空仓比/Calmar）、`/industries`（申万三维赔率/趋势/拥挤度象限与行业分化雷达 `divergences`）及 `/journal`（单笔风险与 `portfolio_summary` 双维集中度、行为审计、框架归因）。**

> **2026-12-21（策略模块 Phase 2）：在 `app/research_web/pit_cockpit_routes.py` 纯标准库 `sqlite3 (mode=ro)` 零磁盘写入边界内新增 2 条只读端点：`GET /api/research/pit-cockpit/etf-universe`（PIT 湖 1,750+ ETF 目录 + 虚拟中债 1Y 现金 `CASH_CN`、快捷预设与国盛 18 条映射规则）及 `POST /api/research/pit-cockpit/etf-backtest`（严格 Pydantic `extra="forbid"`、三层复权总回报重建、严格内连接对齐、月/季/不调仓与费率拖累及 6 大历史危机压力测试，区分 `unavailable_before_inception` 与 `outside_selected_lookback`）。**

> **2026-12-22（策略模块 Phase 3）：在 `app/research_web/pit_cockpit_routes.py` 纯标准库边界内无损扩展 `POST /api/research/pit-cockpit/etf-backtest`（`mode: "static" | "regime_dynamic"` 严格 T-1 零前视五态土壤动态择时与静态基准对比）及 `GET /etf-universe`（识别 `adjustment_factors` 为 `adj_qfq` 且清除未复权告警），并新增 3 条端点：`GET /api/research/pit-cockpit/alerts`（纯只读确定性止损/排雷/Logic OS/五日土壤切换预警与脱敏渠道元数据，零 LLM、零密钥泄露）、`POST /api/research/pit-cockpit/alerts/push`（强制 `X-Research-User-Action: ?1`，支持 `dry_run` Markdown 预览或经既有 `DeliveryChannelStore`/`DeliveryTransport` 外发，未配置诚实返回 `channel_not_configured`）及 `POST /api/research/pit-cockpit/handoff/report-draft`（HTTP 201，强制 `X-Research-User-Action: ?1`，聚合宏观/框架/持仓与可选 ETF 回测快照生成 `source: "strategy_workbench"` 配置周报草稿）。**

> **2026-12-26（Phase P3 DataHub 治理：R4.2 / R6.2 / R14 / R15 / R18）：新增独立路由模块 `app/research_web/datahub/governance_routes.py` 并挂载至 `main.py`，暴露 15 条 `/api/research/datahub/governance/*` 端点（存储许可策略与 fail-closed 写回评估、全局 7 域标准数据字典查询、L0–L5 来源成熟度查询与门禁推进、研究对象主数据跨源解析与登记、跨源可逆语义换算、多市场日历核验、自然语言歧义显式披露与用户偏好设置、10 维场景质量评分、异常/错误分离及全市场缺口分级修复）；全部写操作纳入 `main.py` 统一 `X-Research-User-Action: ?1` 与 `<= 64 KiB` 写边界，OpenAPI 参数说明已全部登记至 `api_parameter_docs.py` 并同步 `architecture-map.json` 与 `api-reference.json`。**

固定报告 `submit_report_run_artifact` 支持可选 `submission_id`。同一运行内重试同一分块返回原摘要，复用标识提交不同内容返回 `submission_conflict`。

`CorrectionResolver.resolve(report, correction_id)` 为内部调用。Host 从鉴权上下文提供操作者并向服务端取证，不开放提交判定或引用清单的 HTTP 接口。

### 自动化业务事件

沿用 Host 与同源检查，租户模式拒绝访问，Automation 关闭时返回 404。`GET /api/research/automations/events` 按 offset、limit 倒序分页，返回 `items` 和 `total`。事件含业务标识、修订号、父事件、规则链、拦截原因与各订阅状态。有前置条件时，`dependencies` 按订阅名列出依赖的事件和订阅，未指定事件编号表示当前事件。首次登记后依赖固定，旧记录可省略此字段。前置订阅全部成功后才能领取，等待期间不增加尝试次数。订阅成功不能替代真实业务就绪检查。

`POST /api/research/automations/events/{event_id}/{subscriber}/retry` 要求 `X-Research-User-Action: ?1` 和正整数 `attempt`。仅重排匹配次数的失败订阅，202 返回更新后的事件，409 表示状态或次数已变化。请求不执行外发。详见[事件协议](../../research-web-automation-events.md)。

> **2026-12-22（资讯中心多源聚合）：在 `app/research_web/discovery/routes.py` 新增只读端点 `GET /api/research/discovery/news-center`（查询参数 `refresh: bool = False`，零模型调用），统一按 `app/research_web/datahub/external_sources.json` 解析并抓取 25 路 DataHub 已登记外部媒体源，返回去重聚合时间线、24H 半衰期热度 Top 10、5 组 29 类分类计数、规则编排今日要闻、24H 热词、6H 分类热度及逐源在线/错误状态（保留既有 `/feed` 与 `/opinions*` 路由不变）；已登记至 `architecture-map.json` 与 `api-reference.json`。**

## 团队项目交接

团队交接由 `multiuser/team_handoff_routes.py` 挂载于独立网关 `/api/server/team-handoff/*`（`POST /projects/{team_id}/{project_id}/checklist`、`GET /projects/{team_id}/{project_id}/{inventory,pending}`、`POST /projects/{team_id}/{project_id}/items/{kind}/{object_id}/{offer,accept,decline}` 与 `GET .../assignment`），内部复用 `TeamHandoff` 的 `inventory`、`decide` 与 `read_assignment`。仅团队管理员或项目负责人可发起清单与指派，自动剔除私人笔记；决定须携带当前修订号，竞争领取时旧修订返回 409。

## 内部取数门面收口（2026-12-25）

`POST /api/research/internal/data/business-query` 不再在路由层直接拼接原始 `BusinessQuery`：`OwnedLatestClsNews` 经 `DataHub.execute_owned_latest_cls_news` 按注册工具 `get_financial_news` 编译并记录遥测，`InternalBusinessQuery` 经 `DataHub.execute_internal_business_query` 校验 DataHub 已注册能力目录并解析规范工具名（未注册能力返回 422），未新增或变更公开 HTTP 路由。

> **2026-12-25 V3-M1 去内置化**：下线 `/static/qa-dist/*` 路由，`/api/research/runtime` 报告 `execution_engine="external_harness"`，`/api/research/sessions/search` 返回 `source="research_web"`（仅检索当前账号活跃外置 Harness 会话），`hot_service.py` 对已下线本地 `services/hot/` 返回 `503 hot_local_runtime_removed`。

> **2026-12-25 P3 DataHub 执行治理**：挂载 `app/research_web/datahub/execution_routes.py` 至 `/api/research/datahub/execution/*`（15 个端点：分级更新与配额审批、声明式源校验/L4+ 动态路由/防轮换绕过优化/退役检查、双主版本工具契约与影响分析、多库逻辑版本对账与 30/90/365 天自动暂停预测、跨域 DAG 规划/干跑预估与 12 资源调度）；所有写端点统一纳入 `X-Research-User-Action: ?1` + 显式 `Content-Length` + 64 KiB 写保护并同步登记 `architecture-map.json` 与 `api_parameter_docs.py`。

## AI 自主数据源接入工作区（R1 / R2 / R19）

`app/research_web/datahub/onboarding_routes.py` 在 `main.py` 挂载 `/api/research/datahub/onboarding/*`（9 项操作：`GET/POST /tasks`、`GET /tasks/{task_id}`、`POST /tasks/{task_id}/{decisions/{decision_id},resume,mapping,verify,drift-check,promote-default}`）。所有写操作纳入 `main.py` 显式写保护（`X-Research-User-Action: ?1` + 明确 `Content-Length <= 64 KiB`）；全部路径与查询参数已在 `api_parameter_docs.py` 与 `architecture-map.json` 登记；长期默认源晋升严格拒绝未显式批准或自动晋升请求（`403`/`409`）。

## DataHub 工具契约自进化（RSI，2026-12-27）

`app/research_web/datahub/rsi_routes.py` 在 `main.py` 挂载 `/api/research/datahub/rsi/*`（7 项操作：`GET /status`、`GET /telemetry`、`GET /proposals`、`POST /evaluate`、`POST /proposals/{proposal_id}/{approve,reject,rollback}`），由严格惰性 SQLite 初始化的 `DataHubRSIService` 驱动，并向 `app/research_web/datahub/contract_policy.py` 注册运行态热插拔 Overlay。所有写操作纳入 `main.py` `local_boundary` 与显式写保护（`X-Research-User-Action: ?1` + `Content-Length <= 64 KiB`），全部路径与查询参数已在 `api_parameter_docs.py` 与 `architecture-map.json` 登记；中/高风险提案（如忽略未知字段、路由建议）严禁自动生效，全部生效规则支持一键即时回滚。

## Phase P3 平台深化接口（`/api/research/platform-v3/*`，2026-12-26）

`app/research_web/p3_platform/routes.py` 挂载 21 个端点（全部写操作均受 `main.py` 统一 `X-Research-User-Action: ?1` 与 `Content-Length <= 64 KiB` 写守卫保护，且 `PlatformV3Service` 严格懒初始化、构造期零文件系统 I/O）：

- **R23.5 知识深化**：`GET /knowledge/parsers`、`POST /knowledge/parse`（Excel 公式与缓存值依赖抽取支持 `openpyxl` 及纯标准库 OOXML 回退、OCR 页区块与 ASR 转录）、`POST /knowledge/graph/edges`、`GET /knowledge/graph/query`（PIT `as_of` 与 `known_at` 双重防泄漏查询）、`POST /knowledge/forecasts/evaluate`、`POST/GET /knowledge/memories` 与 `POST /knowledge/memories/revoke`（`personal`/`team` 隔离、临时会话禁落库与撤权即时清除）。
- **R25.5 能力深化**：`GET /capabilities/industry-map`、`POST /capabilities/industry-map/upsert`（L0–L4 全行业覆盖地图与优先级缺口）、`POST /capabilities/frameworks/resolve`（`base -> industry -> segment/company` 继承与冲突披露）、`POST /capabilities/skills/onboard`（本地 Skill frontmatter、资产上限、路径穿越与密钥泄露拦截）。
- **R26.5 统一多设备调度路由**：`GET/POST /scheduler/nodes`、`POST /scheduler/route`（按宿主能力与心跳鲜活度路由，专属平台能力离线时严格 fail-closed 返回 `host_capability_unavailable`）。
- **R32 影子对照与只读回退**：`POST /cutover/shadow-compare`、`POST /cutover/handovers`、`GET /cutover/handovers/{handover_id}`、`POST /cutover/handovers/{handover_id}/signoff`、`GET/POST /cutover/fallback/{module_id}`（`active`/`read_only_fallback`/`paused` 按模块即时阻断写入并保全历史读取连续性）。

## 报告模块 V2 Phase R-2 接口（2026-12-26）

新增 `GET/PUT/DELETE /api/research/report-runs/{run_id}/placeholders*` 与 `POST .../placeholders/{slot_id}/rerun` 提供占位符/章节 JSON 规则管理与单节重跑；`GET/POST /api/research/report-runs/{run_id}/ooxml/{filename}/{charts,charts/update,workbook/writeback}` 提供 `.docx`/`.pptx` 内嵌原生图表无头更新与 `.xlsx` DataHub/PIT 写回；`GET /api/research/report-runs/export/capabilities` 与 `POST /api/research/report-runs/{run_id}/export/modern` 提供现代 Markdown 出版级 PDF/Word 导出（`save_as_artifact=true` 受 `X-Research-User-Action: ?1` 与主账号管理员边界保护）；`GET/POST /api/research/report-template-packages*` 提供 `.docx`/`.pptx`/`.xlsx` 版本化模板包创建、上传、外置 Harness AI 调整（原子同步 `placeholders.json`）、差异/PPT 防溢出校验、RFC 5987 下载与一键回滚。所有写入接口严格执行 `X-Research-User-Action: ?1` 与 `draft_handoff.py` 主账号管理员边界。

## 研究草稿

`/api/research/research-drafts` 只保存当前账号的研究意图。服务端确定账号、材料许可和历史链接。来源与版本一旦保存即固定，标题不参与身份判定。`dividend-sample` 的 A、B 两张同名测试材料卡仅用于验证草稿流程。其他来源按账号和版本解析，可用范围以材料许可为准。

M1 支持单机模式和 18088 开发预览。预览使用服务端选定的模拟账号，写请求通过 `X-RWB-Page-User` 对照页面账号，旧标签页账号不匹配时返回 401。租户网关须能核实主账号身份，实际部署和账号可用性另验。身份核验失败时返回 `403 draft_identity_required`，禁止回退到单机账号。

| 相对路径 | 用途 |
| --- | --- |
| `GET /sources` | 列出可读材料及版本。`sample` 标明测试材料，`href` 回到对应版本。 |
| `POST /uploads` | 按已核实独立账号上传真实 PDF（`.pdf` + `%PDF-` + ≤30 MiB），在写锁内落盘并返回 `source` 与 `upload` 回执，拒绝 `local_primary`。 |
| `GET /local-catalog` | 只读浏览本机 WorkDisk 受验研报归档目录（校验 APFS UUID、支持 `q`/`broker`/`limit` 筛选），拒绝符号链接与 `local_primary`。 |
| `POST /local-catalog/import` | 将 WorkDisk 目录中选定 PDF 按当前独立账号隔离导入为 `upload:<sha256>` 原件，返回同 `POST /uploads` 的 `source` 与 `upload` 回执。 |
| `GET /sources/upload/{version}/preview` | 按当前登录账号复核上传回执与 SHA-256 后返回原件 PDF，附带 `private, no-store` 与沙箱 CSP；跨账号或缺失返回 403/404。 |
| `POST /preview` | 按 `source_id` 与 `version` 返回选中材料、同账号同版草稿 `matches` 及可比较的 `alternatives`，不写项目。 |
| `GET` 根路径、`GET /{draft_id}` | 列表及详情重新核权。单项受限仅返回编号、草稿状态和原因，不影响其余可读项目。 |
| `POST` 根路径 | 明确新建，提交 `source_id`、`version`、`question`、`as_of` 与 `request_id`。 |
| `PATCH /{draft_id}` | 续接原编号，仅提交问题、研究时点和请求键。 |

同一账号重试相同操作、目标和内容须复用原请求键。响应丢失后重试返回原编号对应的当前草稿，保留其他入口随后保存的修改。更改输入或另建项目须换键，复用原键提交不同意图时返回 `409 request_conflict`。问题去除首尾空白后须为 1 至 2000 个字符，时点使用日期或带时区的时间，输入不合法返回 422。

每个账号最多保留 10,000 个成功保存的不同请求键，新建和修改共用额度。预览、失败和重复提交不占用新额度。满额后，新键返回 `409 draft_capacity`，内存和磁盘索引均保持不变，已有回执全部保留。使用原键重试相同请求时，服务端仍会重新核权，通过后返回该项目的当前草稿。

Store 按账号在 `research_drafts` 下保存 `items` 和 `requests`。旧索引缺少该字段时按空集合读取。草稿和请求记录在同一写锁内一起保存，写入失败恢复原内存状态并返回 `503 draft_save_failed`，可按原请求重试。

跨账号读取返回 404。预览或写入时未获授权、授权撤回返回 403，原件缺失返回 404。所有者重开时可据 `source_denied`、`source_revoked` 或 `source_missing` 确认原因，不能继续编辑或自动换版。保存结果为 `draft`，后续核验须重新确认原件和许可。

### 研究项目的证据与后续操作

以下路径沿用 `/api/research/research-drafts` 前缀。每次按当前登录身份读取，响应设为 `private, no-store`。保存草稿不会触发这些操作。参见[使用说明](../../research-rsi.md)。

| 方法与相对路径 | 用途 |
|---|---|
| `GET /{draft_id}/rsi` | 查看项目修订号、操作历史、可执行动作与缺口。 |
| `POST /{draft_id}/rsi` | 按项目追加一次操作。结果及依赖项随项目保留。 |
| `GET /{draft_id}/rsi/pages/{page}` | 重新核对阅读权限，按项目绑定的版本读原页。 |
| `GET /{draft_id}/rsi/pages/{page}/image` | 重新核对账号阅读权限并通过 `pypdfium2` 将已上传 PDF 指定原页渲染为清晰 PNG 图像（`private, max-age=300`；样例与越权页失败关闭）。 |
| `POST /{draft_id}/rsi/reproduction/sensitivity` | 严格只读（不写入草稿或记录）、零前视、上限 `5×5`（最多 25 格，非法网格返回 `422 invalid_sensitivity_grid`）的二维 `(window, threshold)` 参数敏感性扫描，沿用与既有 RSI 路由一致的账号与草稿访问控制，返回 `baseline`、`best_excess_cell`、`best_sharpe_cell`、`best_drawdown_cell` 及每格真实基准对照绩效。 |
| `GET /{draft_id}/rsi/backtest/vehicles` | 只读查询 WorkDisk PIT 湖可交易 ETF 载体与日线/净值覆盖范围（支持 `q`/`limit`），不构造成交或行情。 |
| `POST /{draft_id}/rsi/backtest/plan` | 基于已批准策略期间（目标仓位经 6 位小数确定性量化以严守账本 8 位小数护栏）与 PIT 湖真实日线/拆分安全分红生成 M5 回测方案与三栏净值预览，可选绑定仅限 M5 的 `pit_lake_replay` 凭据（M6 仍严格要求券商对账单）。 |
| `POST /{draft_id}/rsi/backtest/compare` | 严格只读（`bind_pit_replay_receipt=False`，不写入账本/草稿/回执），对 1–5 只去重 ETF 载体横向对比累计收益、年化 CAGR（跨度≥30天）、最大回撤、夏普（`rf=0`）、跟踪偏离、税费、分红与受限次数，单标缺失或未上市时返回 `eligible=false` 与错误原因。 |
| `GET /review-inbox` | 列出当前受派者可见的复核任务。 |
| `GET /review-inbox/{assignment_id}` | 读取对应的复核材料。项目归属不转移。 |
| `POST /review-inbox/{assignment_id}` | 受派者提交复核意见。用户决定和模拟批准另行提交。 |
| `GET /rsi-controls` | 查看当前账号的全局及项目停止状态和控制修订号。 |
| `POST /rsi-controls` | `stop` 或 `resume_research`。`payload` 包含 `scope` 和 `reason`，范围为 `project` 时另传 `draft_id`，范围为 `global` 时覆盖当前账号。恢复研究不会自动恢复模拟。 |
| `GET /rsi-admin/grants` | 仅主管理员可访问（非管理员/未登录/`local_primary`/伪造头一律 403 失败关闭，`private, no-store`）；返回当前账号 AI 解读授权（非密钥白名单投影）、月度数据绑定及本地 SQLite 月度事实仓覆盖摘要。 |
| `POST /rsi-admin/grants/extraction` | 仅主管理员自助授予当前账号级 AI 研报解读许可，严格限制接收方为内置白名单 `harness://builtin-agy\|builtin-claude\|builtin-codex` 及整型预算上限（`1..100000` 分），原子写入 `0o600` sidecar。 |
| `DELETE /rsi-admin/grants/extraction/{grant_id}` | 仅主管理员撤销指定 AI 研报解读授权（含通配授权撤权遮蔽与幂等 404）。 |
| `POST /rsi-admin/grants/data-binding` | 仅主管理员将已核验的本地 SQLite 月度事实仓字段（须真实存在且通过血缘校验）绑定至当前账号。 |
| `DELETE /rsi-admin/grants/data-binding/{binding_id}` | 仅主管理员解除指定月度数据源绑定。 |

以上 POST 均提交 `request_id`、`expected_revision`、`action` 和对象 `payload`。请求编号最长 128 字符，修订号为非负整数。响应丢失时原样重试。相同编号对应不同请求返回 `409 request_conflict`，新请求使用过期修订号返回 `409 revision_conflict`，应先读取最新状态再决定。项目与停止控制各用自己的修订号。操作完成、独立复核、用户决定及模拟批准分别记录。

项目视图含 `draft_id`、`mode`、`revision`、`records`、`allowed_actions`、`controls` 和 `gaps`。操作历史保留 `id`、`actor`、`created_at`、`action`、`inputs` 与 `result`。提交时使用本项目中对应类型的记录编号，服务端重新检查版本和权限。`complete` 仅表示本次操作已完成。`partial` 和 `blocked` 需回看缺口中的 `completed`、`blocked`、`impact` 和 `resume`。

真实 PDF 以 `upload:<sha256>` 为 `source_id`，`version` 为相同文件摘要。`local_primary` 无法列取真实上传。复核人须持有自己账号的同版上传回执和数据权限。授权独立复核不会转移项目所有人的材料访问权。

模型提取使用服务端按账号、来源和版本登记的许可，检查 `allowed`、`recipient`、`model`、`expires_at` 和 `preference_version`。除显式 `free=true` 外，当前连接器还需按整数分配置 `limit`、`upper_bound`、`fixed_charge` 和 `failure_charge`。客户端不能通过 `payload` 签发许可。外部调用结果未知时保留预留额。

`coverage.numerator` 为定位成功且去重的非空白字符数，`denominator` 为全文非空白字符数，材料不完整或页数不明时为 `null`。`addressed` 统计有引文的页数，`pages` 记录原件页数，`missing` 列出未定位页码。`key_verification` 单独统计关键项的人工确认情况。

| 操作 | 输入关联与限制 |
|---|---|
| `extract`、`verify` | `rsi-sample` 版本 `1` 是独立演练材料。真实会话 PDF 以上传记录及 SHA-256 核权。`extract` 的空对象请求提取，手工登记则传 `items`。`verify` 引用提取记录 `extract_id` 和 `item_id`，提交 `decision`、`reason`。未匹配原页的引文不能确认。 |
| `check_data` | 此处 `extract_id` 指最新人工核验记录的编号。`fields`、`months`、`end_month` 须与原文窗口一致。仅样例可传 `sample_case` 选 `partial` 或 `complete`。真实迁移另传 `target_market` 并单独冻结目标市场数据。 |
| `assign_review`、`reproduce`、`compare` | 先提交独立账号 `reviewer_id` 及带时区的 `expires_at`。复算绑定 `coverage_id` 和 `assignment_id`，冻结版本、参数、容差及样本用途。真实迁移的 `parameters.market` 须与 `coverage_id` 对应的目标及各点标的一致。比较传 `run_ids`。 |
| `review`、`decide`、`backtest` | 复核通过受派入口引用 `run_id`。项目所有人引用 `review_id` 登记决定，账户回测需引用已批准的 `decision_id`。 |
| `freeze`、`approve`、`start` | 分别依赖 `backtest_id`、`freeze_id`、`approval_id`。观察时长、必经事件、风险限制和版本随账户冻结。 |
| `event`、`reconcile`、`resume` | 绑定 `start_id`，事件按 `event_id` 区分。`order` 须以 `signal_id` 引用同次运行、当前策略月的未用信号。受限时只允许在途处理、对账和结束。恢复还需同一运行的 `reconciliation_id`。 |
| `correct`、`improve` | 更正指向原数据记录 `record_id`。改进关联 `start_id`、`baseline_id`、`candidate_id` 和 `review_id`，保留原版本和审议结果。 |

`event.kind=signal` 由服务端按 UTC 观察月确定策略月。真实运行使用上一个已结束的 UTC 月，样例首期对应获批快照末月。`signal.observation_month` 和 `signal.period` 分列这两个日期，`signal_window` 保存当期滚动窗口。缺数据时记录 `blocked` 和缺口，不产生信号事件。同月补齐后使用新的 `request_id` 重新核验并对账。不同月份使用不同的 `event_id`，过期信号不能发起新委托。

`missing_periods`、`missing_days` 和 `missing_events` 分别记录遗漏的策略月、未完成对账的天数和缺少的必经事件。账户凭据缺失导致的 `blocked` 记录会保留首次中断时间。即使随后对账一致，该次运行也不能通过持续观察。结束时冻结观察区间，后到回执只用于善后。`sample_complete` 仅适用于样例，不能据此推断 `observation_complete`。

## Wave 2 只读数据目录与本地湖预览端点（2026-12-31）

- `GET /api/research/data/registry`（`app/research_web/datahub/routes.py`）：无密钥只读端点，返回 `core.asset_registry` 的资产家族 SSOT 摘要与核心基准指数目录（`benchmark_indices`），用于前端与诊断工具对齐权威资产注册表。
- `GET /api/research/data/local-store/datasets/{dataset_id}/preview`（`app/research_web/local_store/routes.py`）：受限只读端点，支持 `limit`（默认 `10`，硬钳位 `1..20`），仅允许查询经 `data_catalog` 白名单登记的统一数据湖数据表样本行；数据湖不可用时返回 `503 lake_unavailable`，未登记数据集返回 `404 unknown_dataset`。

> **2026-12-31 Swarm Wave 3**：将 `multiuser/gateway.py` 拆分为 `multiuser/gateway_parts/` 子模块（路由清单 103 项 1:1 映射至各子模块），不新增、删减或变更任何公开或内部 HTTP 路由、鉴权或隔离边界。

> **2026-12-31 Swarm Wave 4**：在 `multiuser/team_handoff_routes.py` 既有 `/api/server/team-handoff` 路由前缀下新增 5 项团队协作治理端点：`PUT /projects/{team_id}/{project_id}/roles/{user_id}`（项目角色管理）、`DELETE /projects/{team_id}/{project_id}/items/{kind}/{object_id}`（软删除）、`POST /projects/{team_id}/{project_id}/items/{kind}/{object_id}/restore`（恢复）、`GET /projects/{team_id}/{project_id}/deleted`（回收站列表）与 `GET /projects/{team_id}/{project_id}/audit`（审计日志）；同步接入请求追踪 ID、静态/API ETag/304 与 SSE 心跳（主 FastAPI OpenAPI 仍为 871 项操作，新增 5 项已同步至独立网关 API 清单与 Atlas）。

> **2026-12-31 Swarm Wave 5 观测/BFF 路由与后端巨石拆解**：新增 3 项只读/观测接口（`GET /api/research/data/reliability`、`GET /api/research/runtime/telemetry`、`GET /api/research/assets/{symbol}/bootstrap`）并在本地湖数据集预览支持 `?format=columnar`；接线 ETag/304、SSE `Last-Event-ID` 重放与分级 429 限流；拆分 `calendar_parts/`、`pit_cockpit_parts/`、`report_workflows/{route_parts,office_parts}/`，新增 `ai_finops.py`、`product_analytics.py`、`decision_attribution.py`、`ai_native_copilot.py`、`domain_events.py`、`task_backpressure.py`、`llm_privacy_guard.py` 及 `multiuser/{share_links,sso_oauth}.py`（OpenAPI 操作数 871 → 874）。

> **2026-12-31 Swarm Wave 6 平台引擎全量实时接线、多用户安全与十模块拆解**：(1) 将 `main.py` 拆入 `main_parts/`（降至 864L）并新增 11 项 `/api/research/platform/*` 平台引擎路由（`wave6_platform_routes.py`，涵盖 FinOps、产品漏斗分析、PIT 决策归因、AI Copilot、领域事件统计、背压状态与 LLM 脱敏预览，主 FastAPI OpenAPI 操作数 `875 → 886`，业务参数 `970`）；(2) 私网网关新增 14 项协作与安全路由（`auth_admin_routes.py` 6 项 SSO PKCE / 离职交接与审计日志、`team_routes.py` 8 项限时水印分享链接与 SSRF 校验团队通知），接线 `idor_guard.py` IDOR/409 并发守卫与严格 CSP；(3) 拆分 `mentions_parts/`、`mcp_bridge_parts/`、`draft_handoff_parts/`、`external_harness_parts/`、`akshare_parts/`、`zhiqiu_parts/`、`calendar_insights_parts/`、`hot_insights_parts/`、`docker_runtime_parts/`、`hot_manager_parts/`，新增 `static_delivery.py` 与 `deprecation_sunset.py`（RFC 8594 废弃注册表），不改变单进程/私网双入口鉴权与租户隔离边界。

> **2027-01-01 总览实时架构自省与多跳观测路由（`architecture_topology.py`）**：在 `main_parts/routers.py` 挂载 6 项 `/api/research/operations/architecture-*` 只读端点（`GET /architecture-topology`、`GET /architecture-topology/module/{node_id}`、`GET /architecture-topology/history`、`GET /architecture-topology/code-peek`、`GET /architecture-flow/recent`、`GET /architecture-flow/stream`），其中 `code-peek` 严格沙箱限定 `app/research_web/` 允许扩展名并拒绝目录穿越与凭据路径；`main_parts/middleware.py` 接入只读非侵入 HTTP 业务流观察器（过滤被动 GET 轮询）。回归见 `tests/research_web/test_architecture_topology.py`。
