# 修复常驻主实例网关下 FinGPT 转为报告误报 403 primary_administrator_required

macOS 缺陷修复与本平台验收（分支 `fix/report-handoff-resident-gateway`，基线 `origin/master` `5526321f1`）。详情见 [安全边界与验证方法](../../docs/architecture/research-web/05-security-validation.md) 与 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **多用户网关常驻主实例放行边界（`app/research_web/multiuser/gateway.py`）**：
  - 将报告草稿交接路由判定拆分为 `handoff` 与 `use_handoff_bridge = handoff and bool(getattr(pool, "service_only", False) or getattr(backend, "service_only", False))`；
  - 所有非主管理员（普通成员及次级管理员）在任意模式下继续于网关以 403 `primary_administrator_required` 拒绝；`service_only=True` 受管租户桥接模式保持原 `backend.key` + `backend.service_only` + 签名挑战回环核验；常驻主实例直连模式（`service_only=False`、`backend.key=""`）下允许已认证主管理员直通转发至本机回环后端。
- **单主常驻后端交接主身份解析（`app/research_web/report_workflows/draft_handoff.py`、`app/research_web/report_workflow_routes.py`）**：
  - `resolve_request_principal` 在显式 `report_principal_resolver` 存在且返回非合法身份时保持 fail-closed 403 `handoff_identity_required`；仅在纯本机常驻单主回环场景（无 `RWB_TENANT_MODE=1`、`RWB_TENANT_USER`、`request.state.user`、`report_principal_resolver`、`primary_user_id`、`pool`）解析为 `PrincipalContext(principal_id="local_primary", is_admin=True, is_primary=True, auth_source="local_resident")`；
  - `upload_principal` 对 `auth_source == "local_resident"` 返回 `None`，确保裸 `create_app()` 场景下上传所有权回执与既有契约零回归。
- **FinGPT 转为报告错误提示与端到端回归（`app/research_web/ui_frontend/src/FinGPTTerminal.tsx`、`tests/research_web/test_multiuser_gateway.py`）**：
  - 在 `handlePromoteToReport` 中解析结构化 `{error: {code, message}}` 与字符串错误，将 `primary_administrator_required`、`explicit_user_action_required`、`handoff_identity_required` 映射为清晰中文提示；
  - 新增 `test_resident_mode_primary_admin_can_handoff_fingpt_draft_while_non_primary_denied`，端到端覆盖普通成员拒绝、次级管理员拒绝、主管理员 `POST/GET` 交接成功（201/200）及切换 `service_only=True` 后空 `backend.key` 仍 fail-closed（403）。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅调整 multiuser/gateway.py 中报告草稿交接路由在 service_only=False 常驻直连模式与 service_only=True 受管桥接模式之间的分发条件，保持非主管理员 403 边界、签名挑战桥接与进程拓扑不变。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"仅在 draft_handoff.py 的 resolve_request_principal 中补充纯本机单主常驻模式的 local_resident 主身份解析，并在 report_workflow_routes.py 的 upload_principal 中保持本地上传回执语义，未新增路由、持久化结构或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在 FinGPTTerminal.tsx 的 handlePromoteToReport 中补充后端结构化错误码到中文提示的映射并重编译 shell-dist，不改变组件结构、路由或样式令牌。","diagrams":[]} -->
