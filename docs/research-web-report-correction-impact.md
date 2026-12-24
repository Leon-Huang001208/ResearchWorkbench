# 报告来源更正影响追踪与局部更新（R29 Q7=C）

本模块文档记录第 29 轮业务协作 Q7=C 在 Reports 模块（`app/research_web/report_workflows/correction_impact.py`）的引用绑定、影响分析、局部更新与定稿不覆盖契约。本模块不修改 Delivery、Strategy、External Harness 或共享索引文件。

引用清单和更正操作要求整篇正文权限。仅授权章节或指定文件时，单期操作返回 403，全局分析跳过该期；另有整篇授权时按该授权处理。通用列表和详情隐藏引用。专用接口逐条核验来源，更新前同时检查已有和新增引用，拒绝重复标识。缺少服务端核验器或未明确允许时，受保护来源返回 403。应用时引用摘要缺失或已变化返回 409，须重新分析。

## 1. 段落/图表/判断引用绑定

- `GET /api/research/report-runs/{run_id}/citations`：按当前账号 `read` 权限返回期次的来源引用列表。
- `PUT /api/research/report-runs/{run_id}/citations`（须 `X-Research-User-Action: ?1`）：按 `edit` 权限绑定段落、图表、表格、判断或整篇级引用；校验非空 `object_id` 在真实 `OfficeDocument` 中存在；禁止原地修改已正式定稿报告的引用（`409 run_already_finalized`）。

## 2. 更正影响分析（局部定位与整篇待复核回退）

- `POST /api/research/report-runs/corrections/analyze`（全局受权扫描）与 `POST /api/research/report-runs/{run_id}/corrections/analyze`（单期分析）：
  - 先复验来源授权（必须由 `app.state.report_source_access_checker` 明确授权），再逐篇按 `collaboration_acl.evaluate_run_access(..., action="read")` 过滤：全局扫描静默排除未授权报告，单期分析返回 `403`，均不泄露受限标题、正文或存在性。
  - 可精确映射到当前文档对象的引用返回 `impact_scope="localized"`，逐项给出 `old_value`、`new_value`、`diff_source`、`suggested_text` 及方向翻转提示（如 `净流入→净流出`）。
  - 凡来源仅在整篇级引用、引用的 `object_id` 在文档中已失效、或更正事件标记 `unlocalizable=true` 时，强制返回 `impact_scope="whole_report_review_required"`、`whole_report_review_required=true`、`unaffected_sections_confirmed=false` 与明确警示，**绝不宣称其余章节未受影响**。

## 3. 选择性局部更新、定稿不覆盖与独立更正通知交接

- `POST /api/research/report-runs/{run_id}/corrections/apply`（须 `X-Research-User-Action: ?1`）：
  - 校验当前账号 `edit` 权限与主账号管理员写入护栏（与 `multiuser/gateway.py` 一致，普通成员返回 `403 primary_administrator_required`），并复验来源当前未撤权。
  - **仅更新用户勾选的目标**（支持 `overrides` 人工改写，单条上限 24000 字且键必须属于已选中目标），未选中的受影响段落、人工手写段落与审阅批注（`quality_gates.annotations`）100% 保留不动；应用前逐文件校验分析期 SHA-256 及 `expected_revision` / `expected_revisions`，并在内存中预渲染全部文件，中途失败时原子回滚新修订期次或非定稿原稿。
  - **已定稿报告绝不原地改写**：依据原始 `finalization_status == "finalized"` 严格派生新修订期次（`revision_of = original_run_id`、`status="editing"`、`finalization_status="pending"`、`requires_recheck=true`、`requires_reapproval=true`），定稿完整性失效（`invalidated`）或已取消期次（`cancelled`）直接 `409` 拒绝。
  - **绝不自动发送更正通知**：始终返回 `correction_notice_sent=false`、`auto_delivery_triggered=false` 与 `correction_notice_handoff`（`status="pending_delivery_authorization"`），交由 Delivery 按独立交付授权处理。
  - 账本文件 `report-corrections/analyses.json` 损坏、非 UTF-8 或为符号链接时 fail-closed 返回 `503 correction_store_unavailable`，绝不覆盖历史记录；对未授权或不存在的 `run_id` / `analysis_id` 统一返回 `403` 防止存在性探测。

## 4. Python 进程内直调接口

- `correction_impact.get_run_citations(manager, run_id, *, principal, source_checker=None)`
- `correction_impact.upsert_run_citations(manager, run_id, body, *, principal, source_checker=None)`
- `correction_impact.analyze_correction_impact(manager, event, *, principal, target_run_id=None, source_checker=None)`
- `correction_impact.apply_correction_update(manager, run_id, body, *, principal, source_checker=None)`
