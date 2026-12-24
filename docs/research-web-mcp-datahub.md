# WeKnora 的 DataHub 入站工具

通过 `list_skills` 以 `dataset:` 和 `readiness:` 组合筛选时，匹配只表明目录条件成立。读取数据仍需核验当前账号及来源权限。

个人连接的项目委托不授予额外 DataHub 数据集访问权限。项目文件读取沿用原会话授权。

主管理员可在个人 Harness 连接上接收作者指定的[报告局部改稿任务](research-web-mcp-facade.md#报告局部改稿)。数据查询沿用下述授权。

> **2026-12-11 Harness MCP 通道接入**：`/mcp/harness` 复用既有 DataHub 业务任务契约与公开技能查询，仅向持有有效个人 PAT 的外部 Harness Agent 暴露 DataHub 与 Skills 工具。

get_stock_kline 的规范原始日线请求构造下沉至 DataHub contracts，供 MCP 与资产观察
已覆盖的历史区块共用；MCP公共参数、原scope/grant、提交id和status读取保持不变。
资产页面通过原资产API调用该内部合同，不借用外部应用令牌或跨账号MCP上下文。

`get_stock_holders_events(dataset=count_history)` 在原股票域提交东财固定历史户数查询。
每次按页取得原生资料，单独返回报告期和披露时间，暂未认证 PIT。
[输入与覆盖](research-web-business-tools.md#股东户数历史)

## 港美市场查询（2026-12-17）

先通过 `rwb_datahub_catalog` 核对当前账号可用来源。`search_assets` 默认查询境内，港股和美股分别指定 `market="HK"` 和 `market="US"`。用完整证券代码（如 `00700.HK`、`AAPL.US`）提交请求，保存返回的 `id`，通过 `rwb_datahub_status(query_id=id)` 读取冻结结果。港美股快照按最近可得收盘日解释，历史日线要求 `adjustment="none"`。

例如查询恒生指数当前成分，传入以下业务工具参数。

```json
{"name":"get_index_constituents","arguments":{"request_id":"hsi-members-1","index":"HSI","view":"members","page":1,"page_size":100}}
```

检查 `pagination_complete`，还有后续页时更换 `request_id` 并递增 `page`。国金支持 `changes` 调整记录，拒绝 `weights` 和 `as_of`。当前成分不能代替历史样本。详见[数据源与覆盖范围](research-web-datahub.md)。

## 当前账号已配置数据源

OAuth 同意页从业务域目录统计工具数。另有 10 个 `rwb_*` 协议工具，其中 4 个只读冻结资料，6 个用于目录、查询与任务控制，均不计入 48 个业务工具。

入站 MCP 现使用两级主 OAuth scope：`rwb.read`（4 个只读冻结工具）与 `rwb.data.configured`（10 域 48 个业务工具及目录浏览、Schema 查询、执行、状态与取消工具，仅供已登记的 `rwb-weknora` 客户端申请；不再要求或主动广告旧 `rwb.data.query`）。为保持已有授权兼容，服务端仍接受旧 `rwb.data.query` 别名用于 `rwb_datahub_status` / `rwb_datahub_cancel`，但旧 `rwb.data.query` 令牌不会因版本升级或刷新静默获得 `rwb.data.configured`。
同意页说明复用账号的厂商配置、权限及可能计费的原额度，不返回凭据。

- `rwb_datahub_catalog` 返回当前账号 callable 且 allowed 的来源、已实现绑定和业务参数；不取源。
  同一响应的 `business_domains` 按 10 个业务域列出当前可见业务工具（含代码级四态 `availability`）；它是目录元数据，不是权限授予。
- `rwb_datahub_browse_domains` 列出业务域和工具摘要，`rwb_datahub_describe_tool` 返回指定工具的参数定义，`rwb_datahub_execute_tool` 用 `tool_name` 与 `arguments` 提交查询。三者均需 `rwb.data.configured`。
- 十域工具是使用者和 Agent 的正式取数入口（权威契约位于 `app/research_web/datahub/{domains,task_contracts,public_data}.py`）。A 股工具按行情、交易事件、股东、公司资料及公告等用途查找。
  正式工具及参数见 [数据工具（DataHub Tools）](manual/pages/reference-datahub-tools.md)，旧调用的参数转换见 [A 股工具迁移表](research-web-mcp-facade.md#a-股工具迁移)。
- 返回查询继续使用原 status/cancel 和 grant 上下文，保留原件、快照及质量含义。

未配置凭据、依赖缺失、停用或无权的来源不因 MCP 接入变为可调用；外部金融 MCP
也走该账号的 DataHub Provider。scope 与工具目录按当前令牌过滤。
以下公开系列合同和旧 `rwb.data.query` 授权保持兼容行为。

本适配沿 RWB 原账号网关、OAuth、Host、DataHub 与 Provider 工作。它让外部研究宿主提交有界公开数据查询，RWB 保留来源选择、供应商调用、权限、缓存、快照、原件及金融质量语义；不把 DataKey、账号根、URL、SQL 或命令交给外部宿主。

## 权限与兼容

默认仍申请 `rwb.read`。旧授权、旧刷新令牌和四项冻结读取工具保持原行为，不能调用 Provider，也不会因版本升级获得新权限。只有显式登记的 `rwb-weknora` 客户端可另申请 `rwb.data.configured`（主发现元数据 `scopes_supported` 为 `["rwb.read", "rwb.data.configured"]`；`rwb.data.query` 仅保留作为历史授予令牌的向后兼容别名），且必须同时申请 `rwb.read`。新的同意页明确说明 DataHub 取数、账户凭据复用与隔离冻结快照；拒绝不产生授权。

SDK 发现与令牌响应使用标准空格分隔 scope；已存授权 scope 与刷新请求必须一致，不能通过 refresh 为旧 read grant 增权。现有 SQLite 表与注册行不做结构迁移；既有客户端注册的 `rwb.read` 基线继续核验，WeKnora 可申请的额外 scope 由固定客户端代码声明。撤销、停用账号与改密的原链继续适用。

仅有 `rwb.read` 的令牌只看到四项冻结读取工具。旧 `rwb.data.query` 授权额外兼容下表两项，`rwb.data.configured` 也可使用这两项。

| 工具 | 参数 | 行为 |
| --- | --- | --- |
| `rwb_datahub_status` | `query_id`、`offset=0`、`limit=100` | 读取本授权的状态；完成后返回原 manifest 和校验过的分页 rows |
| `rwb_datahub_cancel` | `query_id` | 取消本授权的准确在途查询，已完成结果保留，不自动重取 |

早期公开序列合同中，`source` 仅 `ext_fred` 或 `ext_bls`，系列仅字母、数字、下划线，日期跨度最多366天。服务端构造原 `BusinessQuery`，固定 `external_data/series`、`research/strict`、`refresh=true`、无 fallback，最多500行。FRED 使用清单内 Graph CSV；BLS 使用清单内 Public Data API v2 的系列 POST，不增加 API Key 或可选收费参数。BLS 按起止日期所在年份请求，返回的年月范围与原限制必须据 manifest 判断，不能把它伪装成精确日频。

示例：

```json
{
  "request_id": "dff-20240102-08",
  "source": "ext_fred",
  "series_id": "DFF",
  "start_date": "2024-01-02",
  "end_date": "2024-01-08"
}
```

## 执行链

Facade 只选择原账号已存活的 Host。它不通过 MCP 冷启 DSH、scheduler 或其他业务恢复。Host 沿新增 `POST /api/research/data/contexts`，在现有 Store 中为这个 OAuth grant 注册一个 `created=false`、`source_scope=["datahub"]` 的上下文；不调用 `ResearchService.create` 或 native RPC。grant ID 由受信 Facade 注入，不是 MCP 工具参数。

`main.py` 的 service-only HTTP 入口显式允许数据上下文创建、查询提交、按ID读状态及取消；原生会话提交、模型配置和来源配置写入继续拒绝。仅把路由注册进裸 FastAPI 不代表该实际入口已通过，验收还覆盖真实 `create_app` 中间件及 RuntimePool 启动的独立 Web Host。

然后复用原 `POST /api/research/data/queries` 和 `GET /api/research/data/queries/{id}`。幂等键由 grant 与客户端 request_id 组合；同键同参复用原查询，新增记录对同键异参返回409，不重发 Provider。旧无参数摘要的研究台记录保持旧读取语义。取消复用原 DataHub 的准确 call_id，并处理尚未开始的 desk 外层任务，避免查询被取消后仍显示 running。

状态与取消先校验查询的 session 正是当前 grant 的上下文，且为本批公开外部系列。完成数据通过既有冻结读取协议，校验 manifest/rows SHA、保留分页与原数据字段。此结果权限不把其他资料自动加入旧四工具的选材白名单。每次工具在返回结果前再次检查令牌/授权，读取中撤权时不返回已读内容。

## 金融验收边界

HTTP 受理、Provider 执行结束、数据质量可用分别判断。`status=completed` 可能对应 `dataset.status=failed`；单列的 `data_success` 复用原 DataHub `quality_accepted` 判据，running时为null，不把执行结束当数据通过。BLS 403、来源错误、取消、缺失或未知 PIT 不变成成功；原始 `.` 等供应商缺失表示不得补为0。字段单位为 `provider_defined` 时仍未知，须另有官方元数据证据才可在报告中解释。

本模块离线测试使用真实 OAuth/SDK、Store、HTTP 路由和 DataHub，外部 Provider 响应为合成。它不认证真实金融网络、WeKnora 模型、生产 OAuth 或浏览器；这些由本任务现场验证单列。无新增 Python 依赖，公开安装入口及固定 MCP SDK 继续适用，Mac 干净安装需最终候选 CI。

## 本机首个真实闭环（2026-11-23）

同一 WeKnora 会话经实际 MCP query/status、隔离 RWB Host 与原 FRED Provider 取得七行 snapshot；随后实际读取 Skill、编辑并运行沙箱脚本，下载11个产物。Root 独立比较了完整 MCP 状态、脚本输入、算术、source/as_of/SHA，以及三份 raw 与 manifest，均与该样本一致。另一 FinGPT Agent 读取同一快照，没有再发一次取数。

这仍是隔离账号和固定公开样本。数据保留 FRED 原始字段；`provider_defined` 不能自行解释成已核单位，缺失和当前vintage限制不变，未证明 PIT／历史当时可得、BLS实源或 Wind/iFinD/天软覆盖。沙箱临时 Git 仓库的编辑／diff不能替代 RWB 持久代码项目，独立 Agent 对话不证明原生子Agent层级。正式 RWB 产品入口、跨设备独立主机名、旧会话与业务数据接管仍需后续实际验收；本记录不宣布生产替换完成。

## 股票快照共享契约（2026-11-27）

`get_stock_quote` 现在与 `get_stock_kline` 同构：两者都经 `datahub/contracts.py` 的共享构造函数，
由该层固定 capability、规范证券身份、数量上限与字段白名单，MCP 层不再各自维护一套校验。
契约拒绝空列表、重复资产、非法代码、空字段、未知字段与重复字段，报 `invalid_asset` /
`invalid_asset_count` / `invalid_quote_field`。

同一次真实取数暴露了本来的缺陷：akshare 分支此前把 `涨跌幅`、`总市值` 硬编码为 `None`，
而日线响应已带今收、前收与 `outstanding_share`。现在只在两个输入都存在时计算，
缺失则保持 `None`，不猜测也不补零。实测 `600519.SH` 与 `000001.SZ` 返回
`status=complete`，涨跌幅分别为 −0.396% 与 +0.4032%。

`名称`、`市盈率-动态` 仍为空——当前网络无法访问东财全市场 spot 接口，
不用其他来源填补。快照与其他 capability 仍没有仓库规划，只有 `market_bars` 可规划。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 2 边界复核 -->
2026-11-30 DataHub Phase 2 仅在既有 Wind 七域业务工具 `get_economic_series` 扩展声明式宏观序列路由表，新增 `us_dff`/`us_dgs10`/`us_cpi`/`us_unrate` 复用既有 `ext_fred` 官方公开 CSV 入口与冻结快照链；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase2-macro.md`。

<!-- 2026-11-30 DataHub Phase 3 边界复核 -->
2026-11-30 DataHub Phase 3 在 `get_stock_kline` / `get_stock_financials` 接入显式 `.US` 美股（路由至既有 `openbb` 适配器），并在 `rwb.data.configured` 下从 `tools/list` 收口隐藏旧 raw 取数入口 `rwb_datahub_query` 与 `rwb_datahub_business_query`；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase3-openbb-convergence.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

## Phase 6 七域工具

有 `rwb.data.configured` 的客户端可在 `financial_docs` 发现 `search_announcements`、
`get_stock_news`、`search_research_reports`，在 `economic_data` 发现
`get_economic_calendar`。提交后用查询 `id` 调用 `rwb_datahub_status` 读取冻结结果。
来源、窗口和分页参数见[业务工具合同](research-web-business-tools.md#phase-6-文档与财经日历)。

<!-- 2026-12-03 Phase 1 契约所有权与两级 OAuth 收敛 -->
2026-12-03 `mcp_facade/tools.py` 仅保留 7 个 `rwb_*` 只读/控制协议配套工具；入站 OAuth 主发现范围收敛为 `["rwb.read", "rwb.data.configured"]`（`rwb.data.query` 保留向后兼容别名用于历史授予读取 `status`/`cancel`，暴露 6 个工具，不能静默升权）；`rwb.data.configured` 暴露全部 7 域 52 个业务工具与 7 个协议配套工具（共 59 个工具），7 域与 52 工具契约权威移入 `app/research_web/datahub/{domains,task_contracts,public_data}.py`，`DataHubBackend.query` 死方法移除。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：DataHub 业务工具目录扩展至 9 域 63 工具（新增 `derivatives_data` 6 工具、`industry_alt_data` 3 工具及 `read_research_report`、`get_earnings_transcript`），连同 10 个 `rwb_*` 配套工具共 73 个入站 MCP 工具。**
> **2026-12-13（Harness 客户端遥测）：`mcp_facade/harness.py` 记录外部客户端名称与最近接入时间，不影响既有 DataHub 工具路由、只读冻结快照门禁及 OAuth scope 边界。**

> **2026-12-13（V2 Track D M5+M6）：`mcp_facade/harness.py` 扩展只读 PIT 工具至 8 项（新增动态常胜框架与因子货架只读查询），不改变既有 DataHub 10 域 47 工具路由、只读冻结快照门禁及 OAuth scope 边界。**

固定报告写入另按领取连接校验。同一账户下的取数权限不能替代其他连接的报告领取身份。详见[固定报告交接](research-web-mcp-facade.md#固定报告研究任务交接)。
