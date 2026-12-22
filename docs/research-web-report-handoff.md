# 报告侧草稿交接幂等接收、授权与来源更正局部更新

本模块文档记录第 29 轮业务协作（Q6=C、Q7=C）在 Reports 模块（`app/research_web/report_workflows/`）的落盘契约、权限边界与验证口径。本模块不修改 Strategy、Delivery、External Harness 或共享索引文件。

## 1. 报告侧真实幂等草稿接收与重试找回（Q6=C）

实现位于 `app/research_web/report_workflows/draft_handoff.py`，路由挂载于 `app/research_web/report_workflow_routes.py`（前缀 `/api/research`）。

### 1.1 临时预览与正式草稿分离

- `POST /api/research/report-runs/handoffs/preview`：仅返回内存态结构化预览（`preview_id`、`persisted: false`、`in_formal_report_list: false`），**不创建**项目、运行记录或索引条目，不进入正式报告列表。
- `POST /api/research/report-runs/handoffs/drafts`（必须携带 `X-Research-User-Action: ?1`）：显式保存正式草稿，落地真实 `.docx` 产物与 `source_handoff` / `source_citations` 元数据，首次创建返回 `201`（`created: true, idempotent_replay: false`）。
- 创建草稿**绝不**触发定稿批准或对外发送：始终固定 `status="editing"`、`finalization_status="pending"`、`delivery_status="pending"`、`approved=false`、`sent=false`、`auto_delivery_triggered=false`。

### 1.2 真实幂等、断网重试找回与另存新草稿

- 幂等键按 `(account_id, request_id)` 持久化于 `report-handoffs/draft-index.json`（原子写入 + catalog 互斥锁），同时记录 `(source_kind, source_run_id, payload_sha256)` 原始请求指纹。
- **断网/响应丢失/重启重试**：同账号以相同 `request_id` 与相同原始入参重发（即使期间研究员已人工修改草稿正文），返回 `200` 与**同一份 `draft_id`**（`created: false, idempotent_replay: true`），不产生重复草稿；并发重试在锁内串行收敛为 1 份草稿。
- **同键异参冲突**：同账号用同一 `request_id` 提交不同来源或不同内容时，fail-closed 返回 `409 handoff_idempotency_conflict`。
- **显式另存新草稿**：传入 `save_as_new: true` 与新的 `request_id`（或省略由服务端分配新键），为同一来源创建独立的新草稿期次并保留原草稿。
- **重试找回与双向追踪**：
  - `GET /api/research/report-runs/handoffs/drafts?request_id=...&source_kind=...&source_run_id=...`：策略页可按原 `request_id` 或来源运行 ID 找回当前账号已保存的正式草稿及跳转 `editor_url`。
  - `GET /api/research/report-runs/{run_id}/handoff`：报告页回溯来源实验/快照/版本/观察池版本/主张版本与来源路由 `source_route`。

### 1.3 账号与来源授权边界

- 调用方身份仅从服务端受控上下文解析（`request.state.user` → `app.state.report_principal_resolver` → `RWB_TENANT_USER` → 本地默认 `owner_default`），不信任客户端伪造账号；若传入 `expected_account_id` 与已认证身份不符则返回 `403 handoff_account_mismatch`。
- 预览、首次保存、幂等重放、找回查询与来源读取均**重新校验当前账号、目标项目写入权限及来源授权**（支持 `app.state.report_source_access_checker` 挂接跨模块鉴权器）；未授权或来源撤权一律 fail-closed 返回 `403`，不回显受限标题、正文或跨账号存在性。
- 新建报告项目时自动将 `collaboration_acl` 所有者绑定为当前认证账号（默认 `personal` 空间）。
- **主账号管理员写护栏（对齐 `multiuser/gateway.py`）**：多用户网关限定 `/api/research/report-workflows`、`/api/research/report-runs`、`/api/research/report-projects` 仅主账号管理员可写。本模块路由全部位于 `/api/research/report-runs/handoffs/*` 下，且后端写入函数同步校验主账号管理员身份（非主账号租户或非管理员返回 `403 primary_administrator_required`），普通成员不可绕过。

### 1.4 R32 可信冻结观察池成员、证据隔离与缺口契约

- **可信冻结观察池快照（`frozen_pool_snapshot`）**：接收 `pool_id`、`snapshot_id`、`as_of`、`members`、`snapshot_sha256`、`source_contract`（`watchlist_run_snapshot` | `market_pool_snapshot`）、`execution_id`，纳入幂等指纹，支持 `app.state.report_pool_snapshot_checker` 复验当前账号对观察池的权限。
- **证据来源硬隔离（`evidence_refs`）**：严格区分 `knowledge_original` 与 `datahub_capture`。**DataHub 的 `capture_ref` 严禁作为知识库原件提交或标记**，违者直接 fail-closed 返回 `422 datahub_capture_not_knowledge_original`；纯 `datahub_capture` 仅记入 `datahub_captures`（`usable_as_knowledge_original: false`），并在 `gaps` 中显式标注 `knowledge_original_missing`。
- **显式缺口汇总（`gaps` / `has_gaps`）**：自动汇总未附带冻结池快照、缺失知识库原件以及调用方声明的 `declared_gaps`，同时落盘到 `source_handoff.gaps`，不掩盖缺口。

### 1.5 Python 进程内直调接口（供上游模块离线联调或父树集成）

- `draft_handoff.preview_handoff_draft(manager, payload, *, principal, source_checker=None, pool_checker=None)`
- `draft_handoff.intake_handoff_draft(manager, payload, *, principal, header_request_id=None, source_checker=None, pool_checker=None)`
- `draft_handoff.lookup_handoff_drafts(manager, *, principal, request_id=None, source_kind=None, source_run_id=None, limit=20, source_checker=None, pool_checker=None)`
- `draft_handoff.get_run_handoff(manager, run_id, *, principal, source_checker=None, pool_checker=None)`
