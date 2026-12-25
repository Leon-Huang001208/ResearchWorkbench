# 报告侧草稿交接幂等接收、授权与来源更正局部更新

## 正式实验接线

`source_kind=experiment` 要求正式实验与权威观察池执行双重核验。`source_run_id` 和 `source_version` 对应正式运行的 `run_id` 和 `frozen_version`。`frozen_pool_snapshot` 使用 `watchlist_run_snapshot`，`pool_id`、`snapshot_id`、`as_of`、`members`、`snapshot_sha256`、`execution_id` 分别绑定冻结池 ID、池版本、冻结时间、按实验顺序排列的代码、成员摘要和观察池实际执行 ID。执行号必须与该版本 `locked_inputs.parameters.watchlist_execution_id` 逐字符相同，遵循 Market `RunKey` 的 `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`。实验运行 ID 不能替代观察池执行 ID。两次执行即使样本相同也不能交换执行号。修订仅使用修订版自身的冻结参数。缺键的旧实验仍可查看历史，正式转引需通过修订补齐执行号。该键仅绑定来源，不能授予访问权限。独立服务必须通过 `app.state.report_pool_snapshot_checker` 按当前主体回放执行并核对快照，缺少权威来源时返回 403。自填样本只能用于实验。预览、保存、重试、按键找回和详情均复核。额外授权检查可以拒绝访问，不能跳过实验回放。其他来源须由服务端提供授权检查。普通租户报告禁用策略保持不变。附着实例若缺少可信的报告身份或实验身份，拒绝交接。

本模块文档记录第 29 轮业务协作（Q6=C、Q7=C）在 Reports 模块（`app/research_web/report_workflows/`）的落盘契约、权限边界与验证口径。正式实验来源接入策略存储，首次分派通过 External Harness 在目录写入待完成标记。

## 1. 报告侧真实幂等草稿接收与重试找回（Q6=C）

实现位于 `app/research_web/report_workflows/draft_handoff.py`，路由挂载于 `app/research_web/report_workflow_routes.py`（前缀 `/api/research`）。

### 1.1 临时预览与正式草稿分离

- `POST /api/research/report-runs/handoffs/preview`：仅返回内存态结构化预览（`preview_id`、`persisted: false`、`in_formal_report_list: false`），**不创建**项目、运行记录或索引条目，不进入正式报告列表。
- `POST /api/research/report-runs/handoffs/drafts`（必须携带 `X-Research-User-Action: ?1`）：显式保存正式草稿，落地真实 `.docx` 产物与 `source_handoff` / `source_citations` 元数据，首次创建返回 `201`（`created: true, idempotent_replay: false`）。
- 创建草稿**绝不**触发定稿批准或对外发送：始终固定 `status="editing"`、`finalization_status="pending"`、`delivery_status="pending"`、`approved=false`、`sent=false`、`auto_delivery_triggered=false`。

### 1.2 真实幂等、断网重试找回与另存新草稿

幂等重放、草稿找回和来源查看在运行记录的深拷贝上复核当前报告正文读取权，授权环节不提取正文片段。撤销单条分享后，其他有效授权或团队、项目空间默认权限仍可能允许读取。该判断只适用于当前报告，不能证明全局成员身份。

- 幂等键按 `(account_id, request_id)` 持久化于 `report-handoffs/draft-index.json`（原子写入 + catalog 互斥锁），同时记录 `(source_kind, source_run_id, payload_sha256)` 原始请求指纹。
- **断网/响应丢失/重启重试**：同账号以相同 `request_id` 与相同原始入参重发（即使期间研究员已人工修改草稿正文），返回 `200` 与**同一份 `draft_id`**（`created: false, idempotent_replay: true`），不产生重复草稿；并发重试在锁内串行收敛为 1 份草稿。
- **同键异参冲突**：同账号用同一 `request_id` 提交不同来源或不同内容时，fail-closed 返回 `409 handoff_idempotency_conflict`。
- **显式另存新草稿**：传入 `save_as_new: true` 与新的 `request_id`（或稳定的 `Idempotency-Key`，缺失返回 422），为同一来源创建独立的新草稿期次并保留原草稿。
- **重试找回与双向追踪**：
  - `GET /api/research/report-runs/handoffs/drafts?request_id=...&source_kind=...&source_run_id=...`：策略页可按原 `request_id` 或来源运行 ID 找回当前账号已保存的正式草稿及跳转 `editor_url`。
  - `GET /api/research/report-runs/{run_id}/handoff`：报告页回溯来源实验/快照/版本/观察池版本/主张版本与来源路由 `source_route`。

目录已落盘而索引尚未更新时，按已持久化的账号、请求键和指纹修复索引。同键冲突或索引损坏会拒绝继续写入。分派简报写入失败时，在目录锁内回滚新建期次和项目。首次写入期次时保存账号和请求键的联合摘要，期次标为编辑中。进程中断留下的未完成期次拒绝正文、简报和来源读取，同一账号与请求键重试返回 503，须先核对原期次。旧期次缺少摘要时无法判断归属，暂停新交接写入。

### 1.3 账号与来源授权边界

- 调用方身份仅从服务端受控上下文解析（独立服务通过 `request.state.user` 或 `app.state.report_principal_resolver` 解析，租户服务通过受信网关上下文解析，均须明确具备主账号和管理员身份），不信任客户端伪造账号；若传入 `expected_account_id` 与已认证身份不符则返回 `403 handoff_account_mismatch`。
- 预览、首次保存、幂等重放、找回查询与来源读取均**重新校验当前账号、目标项目写入权限及来源授权**（支持 `app.state.report_source_access_checker` 挂接跨模块鉴权器）；未授权或来源撤权一律 fail-closed 返回 `403`，不回显受限标题、正文或跨账号存在性。
- 新建报告项目时自动将 `collaboration_acl` 所有者绑定为当前认证账号（默认 `personal` 空间）。
- **主账号管理员写护栏（对齐 `multiuser/gateway.py`）**：多用户网关限定 `/api/research/report-workflows`、`/api/research/report-runs`、`/api/research/report-projects` 仅主账号管理员可写。仅持密钥的主租户服务可接收网关复核主管理员会话后转发的四个交接操作，后端同步校验主账号管理员身份（非主账号租户或非管理员返回 `403 primary_administrator_required`），普通成员不可绕过。

公开运行投影不包含来源交接记录、引用和编辑器创建参数。正文、下载、历史复制和编辑沿 `editor.source` 逐级核验来源与冻结池，缺失祖先或循环引用时拒绝访问，派生稿不复制交接元数据。预览、提交、同键重放、草稿找回与单期来源读取按需依次取得交接锁、目录锁和实验锁。取得最后一把锁后重新解析当前身份并取得最新冻结池核验器，实验来源在实验锁内复核状态、版本与来源权限并生成读取结果。列表内有实验时整批共用一次实验锁，身份失效拒绝整次查询，单条来源或池撤权时不按键查询会过滤该条。主租户的四项交接能力不包含编辑器列表、打开与文档接口，返回的 `editor_url` 仅供具备编辑权限和相应路由的环境使用。

### 1.4 R32 可信冻结观察池成员、证据隔离与缺口契约

- **可信冻结观察池快照（`frozen_pool_snapshot`）**：接收 `pool_id`、`snapshot_id`、`as_of`、`members`、`snapshot_sha256`、`source_contract`（`watchlist_run_snapshot` | `market_pool_snapshot`）、`execution_id`，纳入幂等指纹，独立服务通过 `app.state.report_pool_snapshot_checker` 复验当前账号对观察池的权限，受管租户只接受下述在线复核。
- **证据来源硬隔离（`evidence_refs`）**：严格区分 `knowledge_original` 与 `datahub_capture`。**DataHub 的 `capture_ref` 严禁作为知识库原件提交或标记**，违者直接 fail-closed 返回 `422 datahub_capture_not_knowledge_original`；纯 `datahub_capture` 仅记入 `datahub_captures`（`usable_as_knowledge_original: false`），并在 `gaps` 中显式标注 `knowledge_original_missing`。
- **显式缺口汇总（`gaps` / `has_gaps`）**：自动汇总未附带冻结池快照、缺失知识库原件以及调用方声明的 `declared_gaps`，同时落盘到 `source_handoff.gaps`，不掩盖缺口。

### 1.5 Python 进程内直调接口（供上游模块离线联调或父树集成）

- `draft_handoff.preview_handoff_draft(manager, payload, *, principal, source_checker=None, pool_checker=None)`
- `draft_handoff.intake_handoff_draft(manager, payload, *, principal, header_request_id=None, source_checker=None, pool_checker=None)`
- `draft_handoff.lookup_handoff_drafts(manager, *, principal, request_id=None, source_kind=None, source_run_id=None, limit=20, source_checker=None, pool_checker=None)`
- `draft_handoff.get_run_handoff(manager, run_id, *, principal, source_checker=None, pool_checker=None)`


### 1.6 主租户在线复核

网关仅为预览、保存、找回、来源详情四条交接操作登记一次性请求号。登录会话保留在网关请求闭包中，租户仅收到随机请求号和原有实例认证头。请求号绑定方法、路径、查询、正文及实际转发的 `Idempotency-Key` 和 `X-Research-User-Action`，重复头拒绝处理。租户使用独立随机挑战认领一次。网关收齐响应、转发失败、取消或断开时注销请求号，有效期最长 60 秒。仅这四项 JSON 操作在网关缓冲响应（上限 32 MiB），等待关闭上游及释放写入票据后，按原会话、主账号、角色、改密状态、服务模式和实例密钥再次复核，失效则拒绝发送正文。浏览器传入的身份或请求号不参与授权。

回调复用 `RWB_DATA_BRIDGE_URL` 的 `http://127.0.0.1:端口` 与 `RWB_DATA_BRIDGE_HOST`，仅接受本机直连 `POST /api/server/internal/report-handoff/check`，拒绝浏览器凭据和代理转发头。网关按原会话重查账号、管理员角色、强制改密、主账号、服务模式和当前实例密钥。冻结池只读回放当前账号 `purpose=experiment` 的既有执行，并比对完整快照。租户另核对实验状态、版本与冻结执行号。仅持实例密钥无法取得授权。

回调应到达发起转发的同一网关进程。密钥轮换、回调缺失、跨进程未命中或复验失败均拒绝访问。普通租户、无密钥附着实例、编辑和下载范围保持原限制。请求释放不会回滚先前已经提交的保存，重试沿用原幂等键。
