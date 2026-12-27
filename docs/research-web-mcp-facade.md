# RWB 入站 MCP 私网只读合同

`list_skills` 的 `query` 按空格组合筛选，所有条件须同时满足。读取指南时可把目录版本作为 `expected_version` 传给 `get_skill_guide`。收到 `skill_version_conflict` 后重新浏览目录并核对变化。

## 固定报告研究任务交接

具备配置数据权限的入站 MCP 连接用 `list_report_workflows` 查到期项目，按 `run_id` 调用 `claim_report_run` 领取派单和版本简报。未领取的派单保持 `dispatched`，仅到期的 `mcp_pull` 项目等待轮询。RWB 不代为推理或自动切换执行方。个人 `/mcp/harness` 的段落改稿工具保持独立。

领取后，`update_report_run_status` 和 `submit_report_run_artifact` 必须使用原授权连接。`agent_name` 仅供展示。原有未绑定的人工上传仍可处理未绑定任务。已绑定任务不能通过普通网页上传替换产物。审阅仍由报告业务入口负责。

固定报告走 OAuth `/mcp`。后端就绪后、转交前再次核对原授权，失效时不转交。已转交的写入可能在撤权前完成，返回成功前仍会复核授权。撤权后请由报告负责人核对原期次的文件与收件记录，不要换连接或编号重发。

同一编号可在不同 `run_id` 下独立使用。提供 `submission_id` 时，网关核对期次编号、产物文件名和收件回执。回执只含原 `submission_id`、固定为 `received` 的 `status` 和布尔值 `replayed`。首次收件与重放分别返回 `false` 和 `true`。`report_receipt_invalid` 表示无法确认本次收件，文件可能已经写入。请用原连接、原编号和原内容重试，避免重复追加。未提供提交编号的旧调用保持原有行为。

标识提交会在写文件前保存原始和预期摘要。连接中断后，用原连接、标识及内容重试。已写入时只补记回执，文件发生其他变化时停止。未完成提交期间不能改派其他提交、改变状态或审阅。升级前已领取但未绑定连接的在途任务由人工接续，不允许任意连接接管。

每个文件或分块使用本生产单内唯一的 `submission_id`（1–96 字符）。重试沿用相同标识和内容，`receipt.replayed` 为真时返回原产物摘要与当前任务状态。标识相同但内容、文件名或提交选项变化会报 `submission_conflict`。旧调用省略标识仍可写入，追加重试可能重复。`receipt.status=received` 仅确认接收，`delivery_status=complete` 表示所需格式齐备，`awaiting_review` 表示等待审阅。审阅定稿与实际送达各自需要独立证据。

## 个人连接技能读取

`/mcp/harness` 在 `list_skills` 和 `get_skill_guide` 读取成功后、响应编码前复核个人令牌与账号权限。批量请求等最后一项执行完再统一复核。令牌被撤销、过期或失去配置数据权限，账号被禁用、过期或关闭 Harness 时，成功的技能结果替换为 `-32001 invalid_mcp_token`。账号库不可用时返回 `-32001 temporarily_unavailable`。两种情况均不返回技能文本或结构化内容，原有错误和其他响应保持不变。

## 项目研究委托

查询、领取和回传委托时，个人连接在租户后端准备完成后、转发请求前复核账号启用状态和有效期、Harness 开关、令牌归属、配置数据权限、撤销与到期时间。授权失效返回 `invalid_mcp_token`，账号库不可用返回 `temporarily_unavailable`，两种情况均停止转发。

个人连接通过 `/mcp/harness` 调用 `list_project_tasks` 查询分配给自己的任务标识。最多 16 个文件、合计 96 KiB。以单独请求传入 `task_id` 调用 `claim_project_task` 取得目标、时点、成果要求与选中文件的名称、摘要和 Base64 字节。文件是待核实的资料，不能变更授权。领取会重验项目归属、来源授权、会话退役状态和资料版本。受研究交付合同约束的输出和历史报告版本不能按普通附件交接。项目引用副本须逐层复核原会话的项目归属、访问权限、交付合同与文件摘要。来源缺失、循环引用或任一版本变化时停止交接。人工包使用相同校验。来源变化时可以记录核验未通过，不能核验通过。没有指定连接的任务不会进入队列。

`submit_project_result` 接收 `task_id`、稳定的 UUID `submission_id` 和最多 10000 字符的 `result` 文本。原请求可重放，改写或使用其他提交编号会被拒绝。回执只证明已收件。撤销个人连接或任务授权可阻止后续访问，无法收回已取得的副本。

查询队列、领取和提交都会在转交前以及成功响应编码前复核个人连接和账户。末次复核未通过时，受影响的成功响应改为 JSON-RPC `-32001`，批内其他响应保持原样。写入可能已完成，客户端恢复访问后应使用原提交编号和原文重试。

网关只接受三个字段组成的收件回执。`id` 必须等于请求的 `task_id`，`submission_id` 必须与请求一致，`status` 固定为 `received`。缺项、额外字段或值不符均返回工具错误 `project_receipt_invalid`。保存失败返回 `project_task_save_failed`，不能据此认定已收件。已核验的任务重放时仍返回原收件回执，不会改变核验结论。

重复创建、重复核验及重复提交会复查项目、目标会话和每一级附件来源的访问权限。项目归档或来源不可访问时停止重放，恢复后相同请求可返回原记录且不增加事件。重放不重新核对附件字节。首次提交和首次核验通过仍须验证资料版本，首次记录核验未通过仍要求目标会话可访问且提交编号一致。

网页委托历史按当前项目、目标会话和逐级附件来源过滤。项目归档、会话移出原项目或来源失权时，列表隐藏相应任务，其他可见任务照常显示。用户仍可撤回待领取或已领取的任务。目标会话可访问时，用户仍可首次记录核验未通过。此时若已无法查看原任务，响应仅保留任务编号、状态和界面所需的空字段，不返回成果、附件引用或提交编号。相同核验决定重试仍须通过完整权限检查。原始记录保留，权限恢复后重新可见。

## 报告局部改稿

主管理员在报告编辑器选择一个已有个人连接，指定本期已保存的段落并点击「直接改稿」。外部 Agent 在 `/mcp/harness` 调用 `get_report_edit_task` 读取分配给该连接的下一项任务，空队列返回 `task: null`。外部编排器可在收到用户指令时查询，也可定时查询。该任务随期次保存，关闭网页后仍可处理。

按 `instruction` 改写 `original`，原文按资料处理。调用 `apply_report_edit`，传入原样的 `run_id`、`task_id` 和改后正文 `value`。两工具只在主管理员的个人 Harness 入口提供。写入目标由任务指定，保留数字顺序，改稿上限 24000 字。成功返回文件摘要。收到 `report_task_closed` 时停止回传，数字变化时按原任务修正后重试。一个期次同时支持一项改稿。作者可撤销，修改同一文件或送审会结束任务。审阅与定稿由作者在工作台处理。

## Harness 的八项 PIT 只读工具

`rwb_pit_allocate`、`rwb_pit_diagnose_stock`、`rwb_pit_query_stock_waves`、`rwb_pit_pattern_probabilities`、`rwb_pit_industry_cycles`、`rwb_pit_wisdom_audit`、`rwb_pit_dynamic_frameworks` 和 `rwb_pit_quant_factors` 通过本人后端的[内部只读接口](architecture/research-web/04-api.md#本人后端的-pit-读取)执行。早期六项清单仅描述当时版本。新流程不扩大 `/mcp` 的 OAuth 范围。旧后端、受限运行模式及其他账户的数据库均不得由网关代读。详见[授权与选库](research-web-history-replay.md#web-与-mcp-用哪个库)。

> **2026-12-14 V3 Wave 2 · Track V3-B（`pit_research_bridge.py` V3 五态土壤标签向后兼容）**：`app/research_web/mcp_facade/pit_research_bridge.py` 的 `pit_allocate()` 与 `_read_meta_regime_schedule_from_conn()` 同步兼容 V3 多宽基防抖五态土壤标签（`bull_main_wave`、`rebound_rotation`、`range_chop`、`bubble_overheat`、`bear_defensive`）与历史三态标签，保持纯 Python 标准库 `mode=ro` 只读与既有 `/mcp/harness` 工具签名、鉴权、限流和隔离边界不变。

> **2026-12-13 Track B（M2 · `/mcp/harness` 6 项只读 PIT 工具增强与脱敏联调入口）**：`app/research_web/mcp_facade/pit_research_bridge.py` 现役挂载的 6 项只读工具（`rwb_pit_allocate`、`rwb_pit_diagnose_stock`、`rwb_pit_query_stock_waves`、`rwb_pit_pattern_probabilities`、`rwb_pit_industry_cycles`、`rwb_pit_wisdom_audit`）收紧严格 PIT `<= latest_date` 边界与空值/除零防御，并在 `rwb_pit_diagnose_stock` 只读返回体追加 `seven_dim_resonance`、`wiki_era_slot` 与 `is_st`；配套纯标准库联调核验入口 `scripts/verify_mcp_harness_pit_e2e.py` 严禁绕过 OS Keychain 或输出密文，未提供 `RWB_HARNESS_PAT` 时诚实返回 `MANUAL_REQUIRED`，不改变 `/mcp` 或 `/mcp/harness` 的鉴权、限流与只读隔离边界。

> **2026-12-13 `/mcp/harness` 新增 6 项只读 A 股全历史 PIT 实证工具**：通过纯标准库只读桥接 `app/research_web/mcp_facade/pit_research_bridge.py` 在 `/mcp/harness` 挂载 6 项严格 PIT 实证只读工具（现役名称见上条），仅读取外置研究湖只读产物与技能目录，不改变 `/mcp` OAuth 边界、租户隔离、限流或只读安全契约。

> **2026-12-11 通用 Harness Agent 入站入口（`/mcp/harness`）**：新增无状态 Streamable HTTP 入口 `/mcp/harness`，通过可吊销个人 Bearer PAT（`rwb_pat_*`）鉴权，兼容 2024-11-05 至 2025-11-25 协议版本，仅暴露 DataHub 业务工具与公开 Skills，并严格绑定调用者本人运行中租户后端（不回退主实例）及单 Token 60 次/分限流。

本文件约束供成熟应用调用的入站研究服务。它与 `mcp_runtime/` 的出站第三方工具连接分开，不复用第三方凭据。源码实现、隔离 HTTP、干净安装、实际私网部署、Codex 真机和其他宿主的验收必须分别留证。规划或本地测试不代表部署完成。

## 产品边界

RWB 保留账户与权限、DataHub/Provider、冻结数据、来源证据、档案和质量门；固定 DSH 仍是现有研究入口的执行内核。FinGPT、Claw 的通用聊天和 Agent 执行功能停止扩建，既有入口保持兼容维护；退役需要另一次覆盖、恢复和权限接管验收。

入站 MCP 首版默认关闭，挂载于现有私网 HTTPS 网关 `/mcp`。不开放公网，不增加桌面代理，不通过手填令牌绕开宿主 OAuth。连接、发现和读取不调用 Provider、不发送模型、不创建研究会话，不提交工作流或业务写入。授权存储、审计及必要的既有 RuntimePool 状态记录不算研究执行。

## 规范身份与 OAuth

授权服务与资源服务逻辑分离，共用现有网关进程、账户库与受信配置的 Origin。请求的 Host/Origin、回调和资源不能由转发头或模型参数指定。

| 项目 | 首版合同 |
| --- | --- |
| 资源标识 | 规范 Origin 加 `/mcp` |
| 公开客户端 | `rwb-codex-native`；已有 DSH 或仅服务网关均可显式登记 `rwb-weknora`；均无客户端密码 |
| 回调 | Codex 使用 `http://127.0.0.1/callback`，允许有效回环端口；WeKnora 只接受配置的完整回调，详见下节 |
| Scope | 仅 `rwb.read`，同时受本次授权选材限制 |
| 授权方式 | 授权码与 PKCE S256；现有网页登录后显式同意 |
| 时限 | 授权码 60 秒、单次使用；access token 600 秒；refresh token 604800 秒并轮换 |
| 持久化 | 令牌及授权码仅保存摘要；不保存原始值或 PKCE verifier |
| 发现 | 授权服务元数据和 `/mcp` 的受保护资源元数据；不开放动态客户端注册或 CIMD 抓取 |
| 撤权 | 显式撤权、禁用账户和改密立即使相关授权失效；普通浏览器退出不撤销独立应用授权 |

授权响应必须携带规范 issuer。令牌请求若提交 resource，必须在消费授权码或刷新令牌前验证；省略时继承已绑定资源，不能生成无资源约束的令牌。每次调用和返回材料前重新检查账户、授权、scope、对象和外发资格。Cookie 单独存在不能调用 `/mcp`。

授权存储使用现有账户 SQLite 的增量表，不复制用户库。已有浏览器会话和凭据保持原语义。新表的部分损坏不能被误判为旧版本无表而跳过撤权。

存储安全检查、忙碌或 I/O 故障在授权码兑换与刷新轮换阶段返回 HTTP 503 `temporarily_unavailable`；授权请求创建阶段通过 SDK 返回带 `temporarily_unavailable`、state 和规范 issuer 的已验证回调。不能改写为永久 `invalid_grant` 或用户 `access_denied`。事务失败保留回滚后的原授权状态，服务端不自动重试结果未知的兑换或刷新。

## 选材白名单

首批只允许操作员明确批准的 `public` 或 `synthetic` 冻结材料。批准记录绑定账户、上下文、对象种类、对象引用和原件 SHA-256；默认没有批准材料。客户端声明“公开”、拥有会话、可下载或同意 OAuth 均不能自行赋予外发资格。

批准是服务器受信管理操作，不能通过四个 MCP 工具、授权请求或模型文本完成。用户同意只能缩小到该账户当前批准材料的子集。更换摘要、撤销批准、缺失来源、路径越界或原质量门判为 invalid 时拒绝读取；旧 invalid 产物不能通过新入口导出。

首版的严格只读模式进一步拒绝需解析 discovery/scenario/evidence 交接链的上下文，以及 `outputs/` 产物；来源仅接受已登记在 `inputs/` 的冻结 UTF-8 文本。原因是既有 GET 的交接验证和报告 detail 可能写 readiness/delivery 回执或协调子任务。受信只读模式在同一既有 GET 上提前拒绝这些情形，原浏览器行为和原质量门保持。批准记录也不能覆盖此限制；未来输出交接需要独立无副作用的质量读取设计。

## 四项工具

### 业务工具目录

追加 `rwb.data.configured` 后，原账号目录还包含既有 DataHub 业务工具。其发现元数据由
`app/research_web/datahub/domains.py` 与 `task_contracts.py` 的 10 域 48 个业务工具契约驱动（`mcp_facade/domains.py` 仅作兼容重导出）：`tools/list` 在每个业务工具上标记
`_meta.rwb.business`（含 `domain`、`domain_status` 与四态 `availability`），并在结果级 `_meta.rwb.business_domains` 给出按域分组的工具清单；
`rwb_datahub_catalog` 也在原来源和绑定之外返回 `business_domains`。域目录只描述当前令牌
可见的工具，不改变 OAuth scope、Host 选择、DataHub 查询或冻结读取权限；其中 `bond_data` 的 3 个工具有 1 个具有公开路径。
`analytics_data`（3 项）与 `quant_factor_data`（5 项）域状态为 `credential_required`，未配置对应凭据时执行显式 fail-closed。

协议使用锁定 `mcp==2.2.0` 的 MCPServer 与标准 OAuth 路由，2025-11-25 Tools 基线、无服务端会话状态的 HTTP。SDK 内部格式和密码学不另写一套。仅有 `rwb.read` 时启用四个只读工具，不启用 Prompts、Tasks、Skills 或 Apps 扩展。

| 工具 | 输入与输出边界 |
| --- | --- |
| `rwb_capabilities_list` | 返回批准的数据能力元信息及本次授权可用上下文引用；发现不分配用户后端 |
| `rwb_datasets_list` | 只列指定授权上下文内的冻结数据集 |
| `rwb_dataset_read` | 原 manifest 或分页行；默认 100 行、最多 500 行；不重新生成摘要 |
| `rwb_source_read` | 未指定来源时列批准来源；指定后只读取已有冻结文本，每次最多 12000 字符 |

HTTP 请求最大 64 KiB，响应最大 256 KiB。分页、截断、coverage、缺失、来源和时点明确返回；空值和未知状态不能补成已覆盖。行数上限不保证字节上限，大行或大 manifest 必须明确拒绝或缩小分页，不能静默丢弃字段。

`/mcp` 仅通过 POST 执行协议消息，不提供持久 GET SSE 流。GET 先经过 SDK bearer/scope 认证及 Host/Origin 边界，合法请求及时返回 405 和 `Allow: POST`；缺少令牌、Cookie 单独认证或无效令牌仍返回 SDK 401 challenge，scope 不足返回 SDK 403。SDK 的 ASGI 路由登记为 `methods=null`，仅表示交由处理器判断方法，不声明全部动词可用。

账户由服务器验证令牌确定，客户端参数不能选择账户。只调用固定的既有后端 GET 路径；禁止任意路径、URL、SQL 或命令代理。内部实例控制 key、Cookie、浏览器 Authorization 和用户自选租户头不交给外部宿主。后端选择遵守现有 RuntimePool 容量，超限返回明确忙碌，不扩大运行池。

首版只选择原生命周期中**已运行**的账户后端。MCP 请求不冷启动 Web/DSH pair：现有冷启动会恢复框架采集、发现及报告 scheduler，可能触发取数或研究。缺少存活后端、维护冻结、旧后端缺少只读协议时明确拒绝，不回退到普通 `backend_for` 或关闭已有用户任务。连接、发现和列表不分配实例；批准元数据的可见性也不等于原件已现场核验。取消这一限制需要后续独立、无业务恢复副作用的读取服务设计。

## 安装与操作示例（未执行）

公开安装入口 `./setup-web.sh`、`setup-web.cmd`、`python scripts/setup_web.py` 继续使用已有 Web 锁；本次未引入依赖。已核对 `mcp==2.2.0`、`python-multipart==0.0.32`、`starlette==1.6.0` 与安装器；兼容性仍需同候选 Mac Bootstrap 干净安装证明，当前 `NOT_RUN`。

常驻私有 `resident.json` 可选配置 `mcp_readonly_enabled`，只接受 JSON 布尔值。显式 `false` 优先于进程环境中的 `RWB_MCP_READONLY_ENABLED=1`，不创建 Facade、OAuth 路由或授权表；非法值在账号库或 RuntimePool 初始化前拒绝启动。旧配置缺少该字段时保持环境语义：只有规范 `1` 开启入口，缺省、`0` 或其他值均关闭。此可选字段不自动写入既有配置，不改变启用默认值。既有服务须在独立授权部署后按原受管方式更新，不能因修改当前 shell 自动认定常驻已开启。以下配置例子未执行：

公开 `./rwb server` dispatcher 在既有最小环境上仅传递规范 `0`／`1` 字符串；不传递其他 RWB 开关或模型／供应商秘密。Doctor 也走该实际交接，因此能如实检查显式开关，仍不初始化 SDK 服务或创建账号根。

```bash
RWB_MCP_READONLY_ENABLED=1 ./rwb server doctor --json
codex mcp add rwb --url https://research.tailXXXX.ts.net/mcp --oauth-client-id rwb-codex-native --oauth-resource https://research.tailXXXX.ts.net/mcp
codex mcp login rwb
```

Origin 和 resource 必须换成同一个已批准私网规范地址。GUI 原生 MCP 配置填同一 URL、公开 client ID 与 resource，客户端密码留空；由宿主完成 loopback callback 和 PKCE，不能手填 bearer 或改用代理绕过 OAuth。上述 CLI 语法仅由本机 help 核对，尚未修改真实 Codex 配置或执行登录。

服务器登录后在同意页核对账户、应用和逐项材料；在“已授权应用”撤销。材料批准只能由受信操作员调用 `AuthorizationStore.approve_material(user_id=..., context_id=..., kind=..., object_id=..., sha256=..., classification=...)`，classification 仅 `public` 或 `synthetic`；没有批准 HTTP 端点。批准必须先核实原件和来源许可，不从文件名、客户端声明或可下载性推断公开。

`rwb_dataset_read` 的 `view="manifest"` 返回原 manifest，`view="rows"` 读取已冻结 rows；manifest 原件摘要与 rows 文件摘要各自校验。`rwb_source_read` 省略 `file_id` 时仅列该上下文批准来源；片段摘要不替代来源原件摘要。两项列表基于批准元数据，不表示底层原件现场通过。

`server doctor --json` 中 `mcp_readonly` 只读受私有文件安全门保护的常驻配置、环境开关和分发包元数据。`configuration_source` 区分 `resident`、`environment` 或 `unknown`，`environment_enabled` 单列当前检查进程的环境；合法配置状态为 `disabled` 或 `configuration_pending`，非法或无法安全读取的配置为 `invalid` 且 `enabled:null`，不能据此宣称关闭。Doctor 的 `runtime_verification` 始终为 `NOT_RUN`，授权／连接 `not_checked`，原生 Codex／DSH／WorkBuddy／私网 TLS 均 `NOT_RUN`。安装包存在或版本匹配不等于连接成功；即使启用也不初始化 SDK、授权表、后端或模型，不读取凭据和历史正文。实际网关 `/api/server/health` 的 `mcp_readonly_enabled` 为严格布尔值，来自当前进程是否实际创建 Facade，不采信上游运行池声明；部署须独立检查这个实际运行状态。

## 验收与回滚

隔离验证使用临时账户根、公开/合成冻结材料、真实 HTTP 认证边界和可计数的模拟后端。覆盖无令牌、Cookie 冒充、错误 issuer/resource/scope、过期和重放、PKCE、恶意回调、读取中撤权、四用户隔离、十客户端并发、容量忙碌、摘要与来源质量门、零研究副作用及账户升级兼容。

Codex 真机链必须由用户网页登录并同意，通过原生 OAuth 读取批准公开材料并完成一次报告，独立复核；失败不自动重发。官方 DSH 与 WorkBuddy 的原生 OAuth 单列结果。文档支持、模拟 HTTP 和一个宿主成功均不能替代其他宿主实测。未运行的层级保持 `NOT_RUN` 或 `MANUAL_REQUIRED`。

回滚先关闭入口并撤销应用授权，保留新增授权表供恢复，不删除历史、不回退业务数据、不替换 DSH。常驻更新、真实账户授权及生产迁移不由本地源码实现自动授权。日志只记录主体、授权标识、操作、对象引用、状态和稳定错误码；不记录密码、Cookie、授权码、令牌、verifier 或无界正文。

## 仅服务模式的读取

显式 `--service-only` 使冷启动由登录账户的普通 Web 请求建立单进程后端。只读 MCP 仍只选已存活且经 owner 核验的 Web，保持 OAuth、选材、撤权及内容限制。当前四项工具与现有客户端登记不变，WeKnora 客户端兼容及端到端草稿验收单列。

## 隔离 WeKnora OAuth 客户端

通过 `server serve --weknora-oauth-origin` 显式登记一个 WeKnora 浏览器来源，
同时要求 `RWB_MCP_READONLY_ENABLED=1`。登记不要求 `--service-only`；已有 DSH
和仅服务模式保留各自的后端及存储生命周期。完整回调固定为该来源加
`/api/v1/mcp-oauth/callback`，路径、主机和端口逐字匹配。试点两端使用不同的非默认端口及
`http://127.0.0.1`，以满足浏览器同站点检查。配置缺席时客户端禁用。
同一账户库中改变已有登记的回调会拒绝启动，应先核对授权并使用独立试验根。
暂时移除启动配置会拒绝现有 WeKnora 令牌，永久停用应在“已授权应用”撤销。

WeKnora MCP 设置使用 Streamable HTTP、OAuth 2.0、预注册客户端
`rwb-weknora`、范围 `rwb.read`，客户端密码留空。服务 URL 是隔离
RWB 的规范来源加 `/mcp`。WeKnora 进程必须能访问同一来源的资源发现、
授权服务器元数据及令牌端点，浏览器必须能打开精确的 WeKnora 回调。
在本机登录并逐项选择已批准资料。原四个只读工具及外发资格继续适用。

隔离 HTTP 和 WeKnora 原生进程分别留证。真实模型草稿、私网切换与 Mac 干净安装
属于独立验证门。

## 私网 HTTPS 的 WeKnora 授权

常驻网关的私有配置通过 `mcp_readonly_enabled: true` 与明确的
`weknora_oauth_origin` 登记客户端；`service_only` 仍独立决定研究宿主，
保持 `false` 不接管或重启原主账号 DSH。WeKnora 回调可使用规范 Tailnet HTTPS
来源（可带非默认端口），或在 Mac mini 浏览器内使用明确的回环端口。
RWB 的 HTTPS issuer 与 WeKnora 回调必须使用不同 hostname；同一 origin 也拒绝。
浏览器 Cookie 按 hostname 而非端口发送，因此 HTTPS 9543→同 host 9443 会把
RWB 的 Secure/HttpOnly/SameSiteStrict 登录 Cookie 发给 WeKnora；WeKnora 自身采用
Bearer 登录、不写同名 Cookie，并不能消除这种泄露。跨设备生产须使用不同 hostname。
本机试点可使用 RWB `https://research.tail123.ts.net:9543` 与
WeKnora `http://127.0.0.1:18181` 的回调；这仅适用于在 Mac mini 本机完成授权。

RWB 规范 Tailnet HTTPS origin 也可显式使用非默认端口，例如隔离网关
`https://research.tail123.ts.net:9543`。授权服务器元数据、资源 `/mcp`、
Host/Origin 与回调均保留准确端口，不接受转发头改写身份。端口 0、越界、
userinfo、路径、查询、片段和非 Tailnet 来源仍拒绝。隔离账号验证须使用独立
CookieJar 或浏览器 profile，避免覆盖生产 RWB 登录；不必改既有 443 或 WeKnora 入口。

该登记只修正客户端与宿主模式的耦合，不改变默认关闭、精确回调、PKCE、
issuer/resource、旧授权、批准选材或四项冻结工具。Doctor 只显示配置待验证；
源码回归通过不代表常驻开关、真实 WeKnora OAuth 或 DataHub 实时取数已经验收。

跨站浏览器仅能导航到与预登记客户端及完整回调匹配的 GET 授权入口及其登录页。
这两步忽略已有登录 Cookie，登录和选材同意仍走 RWB 的同源页面。
令牌、MCP、写入和其他路由继续执行原跨站拒绝规则。
既有同一客户端登记的回调更改需要独立处理和重新授权。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 2 边界复核 -->
2026-11-30 DataHub Phase 2 仅在既有 Wind 七域业务工具 `get_economic_series` 扩展声明式宏观序列路由表，新增 `us_dff`/`us_dgs10`/`us_cpi`/`us_unrate` 复用既有 `ext_fred` 官方公开 CSV 入口与冻结快照链；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase2-macro.md`。

<!-- 2026-11-30 DataHub Phase 3 边界复核 -->
2026-11-30 DataHub Phase 3 在 `get_stock_kline` / `get_stock_financials` 接入显式 `.US` 美股（路由至既有 `openbb` 适配器），并在 `rwb.data.configured` 下从 `tools/list` 收口隐藏旧 raw 取数入口 `rwb_datahub_query` 与 `rwb_datahub_business_query`；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase3-openbb-convergence.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

## A 股工具迁移

使用现有 `rwb.data.configured` 授权，通过 `tools/list` 或 `rwb_datahub_catalog` 发现正式工具。静态绑定调用方按下表替换工具名和业务参数。每行继续传原 `request_id`，用同一授权调用 `rwb_datahub_status` 读取原查询 ID 对应的冻结结果。旧名称直接调用返回 `tool_not_found`。

| 旧工具 | 旧 `dataset` | 正式工具 | 迁移后的业务参数 |
| --- | --- | --- | --- |
| `get_stock_market_sample` | `market_page` | `get_stock_quote` | `view="sina_market_page"`，`page` 可选 |
| `get_stock_market_sample` | `daily_sample` | `get_stock_kline` | `view="sina_recent"`，保留 `asset` 和可选 `count` |
| `get_stock_market_sample` | `tencent_daily` | `get_stock_kline` | `view="tencent_qfq_recent"`，保留 `asset` |
| `get_stock_market_sample` | `sina_quote` | `get_stock_quote` | `view="sina_source"`，把 `asset` 放入单元素数组 `assets` |
| `get_stock_market_sample` | `limit_up` | `get_stock_board` | `dataset="limit_up_pool"`，`date`，格式 `YYYY-MM-DD` |
| `get_stock_research_data` | `financial_highlights` | `get_stock_financials` | 保留 `dataset`、`asset` 和可选 `page` |
| `get_stock_research_data` | `billboard` | `get_stock_board` | `dataset="billboard"`，保留 `asset` 和可选 `page` |
| `get_stock_research_data` | `free_float_holders` | `get_stock_holders_events` | `dataset="historical_top10_free_float"`，保留 `asset` 和可选 `page` |
| `get_stock_research_data` | `profile` | `get_stock_profile` | 保留 `dataset` 和 `asset` |
| `get_stock_research_data` | `operations` | `get_stock_profile` | 保留 `dataset` 和 `asset` |
| `get_stock_activity` | `fund_flow` | `get_stock_flow_margin` | `dataset="fund_flow"`，保留 `asset`、`start_date`、`end_date` |
| `get_stock_activity` | `margin_trading` | `get_stock_flow_margin` | `dataset="margin_trading"`，保留 `asset`、`start_date`、`end_date` |
| `get_stock_activity` | `holder_count` | `get_stock_holders_events` | `dataset="latest_count"`，保留 `asset` |
| `get_stock_activity` | `holder_count_history` | `get_stock_holders_events` | `dataset="count_history"`，保留 `asset` 和可选 `page` |
| `get_stock_activity` | `holder_data` | `get_stock_holders_events` | `dataset="latest_top10_summary"`，保留 `asset` |
| `get_stock_activity` | `holder_details` | `get_stock_holders_events` | `dataset="latest_top10_details"`，保留 `asset` |
| `get_industry_snapshot` | — | `get_industry_classification` | 仅传 `request_id` |

迁移时只发送该行列出的业务参数。新浪报价原生视图省略 `fields`，新浪和腾讯日线原生视图省略 `adjustment`，东财财务指标原生分页省略 `period` 和 `periods`。可选参数无值时省略，采用工具默认值。

原 `get_stock_disclosure` 的 `dataset="list"` 和 `dataset="body"` 分别迁移到 `search_announcements` 的 `view="disclosure_list"` 和 `view="disclosure_body"`。完整工具合同见 [数据工具（DataHub Tools）](manual/pages/reference-datahub-tools.md)。

<!-- 2026-12-03 Phase 1 契约所有权与 OAuth 主分级收敛 -->
2026-12-03 `mcp_facade/tools.py` 保留 7 个 `rwb_*` 只读/控制协议配套工具；主 OAuth 发现范围收敛为 `rwb.read` 与 `rwb.data.configured`（`rwb.data.query` 仅保留作为历史授予兼容别名用于 `status`/`cancel`，暴露 6 个工具，不能静默升权）；`rwb.data.configured` 暴露 7 个 `rwb_*` 协议配套工具及 7 域 52 个业务工具（共 59 个工具），并与 `docs/manual/pages/reference-mcp.md` 保持 1:1 标识符与契约同步。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：入站 MCP 新增 3 个混合发现元工具（`rwb_datahub_browse_domains`、`rwb_datahub_describe_tool`、`rwb_datahub_execute_tool`）与大结果自动落盘摘要；`rwb_datahub_catalog` 在 9 域 63 业务工具超 128 KiB 预算时自动折叠 Schema，沿用既有两级 OAuth scope 与只读冻结快照门禁。**
> **2026-12-11（通用个人令牌默认永久有效）：`POST /api/server/me/mcp-tokens` 与 `HarnessTokenStore.create_token` 在未传 `ttl_days` 时默认签发永久有效令牌（`expires_at=None`，改密或停用账号仍自动失效），同时用于本机数据源桥接与 `/mcp/harness` 接入。**
> **2026-12-11（固定报告工作流外部 Harness MCP 接入 PR 3）：`mcp_facade/backend.py` 与 `mcp_facade/tools.py` 同步支持外部 Codex / Harness Agent 巡检到期报告、获取执行简报、认领/回报进度与提交产物，沿用既有认证、scope 与安全边界。**
> **2026-12-13（Harness 客户端接入遥测）：`mcp_facade/harness.py` 为 `mcp_api_tokens` 补充清洗后的 `last_client_hint` 与 `last_harness_at` 遥测字段，供账号页展示已接入的外部客户端标识，不改变既有 OAuth scope 与只读权限边界。**

> **2026-12-13（V2 Track D M5+M6）：入站 `/mcp/harness` 新增 2 个只读 PIT 工具 `rwb_pit_dynamic_frameworks` 与 `rwb_pit_quant_factors`（`pit_research_bridge.py` 纯 stdlib `mode=ro` 只读查询，同步丰富 `pit_allocate` 与 `pit_diagnose_stock` 的 `meta_regime_schedule`），严格校验整数参数拒绝 `null`/`bool`，沿用既有 OAuth scope 与只读权限边界。**

> **2026-12-25（FinGPT V2-M1）：`mcp_facade/harness.py` 与本地受控 `fingpt_harness/mcp_bridge.py` 同步新增 5 项只读工具 `search_knowledge`、`read_knowledge_doc`、`search_report_library`、`read_report_artifact`（命中文档归入 `source_kind="document"`）及 `read_skill_asset`（`get_skill_guide` 同步返回配套 `assets` 清单并严防路径穿越）；引导直调 48 项具名工具并弱化 `rwb_datahub_execute_tool` 描述，校验失败返回精确字段错误与 Schema 摘要，元工具与失败调用不写入来源账本。**

> **2026-12-27（DataHub 声明式契约真相源与 RSI 闭环）：`mcp_facade/harness.py` 的 `rwb_datahub_catalog` 统一复用 `datahub/contract_policy.py::build_compact_catalog`（0.35× 阈值防双份序列化触发 413），`rwb_datahub_execute_tool` 复用 `prepare_business_tool_arguments` 并以最佳努力向 `DataHubRSIService` 回报调用遥测，保持既有 PAT/OAuth scope 与只读权限边界不变。**
