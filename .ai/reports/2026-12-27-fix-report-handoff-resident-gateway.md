# 修复常驻主实例网关下 FinGPT 转为报告误报 403 primary_administrator_required

macOS 缺陷修复与本平台验收（分支 `fix/report-handoff-resident-gateway`，基线 `origin/master` `5526321f1`）。详情见 [安全边界与验证方法](../../docs/architecture/research-web/05-security-validation.md) 与 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **多用户网关常驻主实例放行边界（`app/research_web/multiuser/gateway.py`）**：
  - 将报告草稿交接路由判定拆分为 `handoff` 与 `use_handoff_bridge = handoff and (pool_service_only or bool(getattr(backend, "service_only", False)) or bool(backend.key))`（其中 `pool_service_only` 兼容 `pool.service_only` 与 `RuntimePool` 的 `pool.config.service_only`）；
  - 所有非主管理员（普通成员及次级管理员）在任意模式下继续于网关以 403 `primary_administrator_required` 拒绝；`service_only=True` 或携带 `backend.key` 的受管租户后端均强制走桥接并校验 `backend.key` + `backend.service_only`；仅无密钥常驻主实例直连模式（`pool_service_only=False`、`backend.service_only=False`、`backend.key==""`）允许已认证主管理员直通转发至本机回环后端。
- **单主常驻后端交接主身份解析与受控交付边界（`app/research_web/report_workflows/draft_handoff.py`、`app/research_web/report_workflow_routes.py`）**：
  - `resolve_request_principal` 对畸形 `RWB_TENANT_MODE`（非 `""`/`"0"`/`"1"`）、空 `request.state.user.id`、非可调用或返回拒绝的 `report_principal_resolver`、任一租户绑定环境变量（`RWB_TENANT_USER`/`RWB_TENANT_PRIMARY`/`RWB_TENANT_SERVICE_ONLY`/`RWB_TENANT_GATEWAY_KEY_FILE`）或 `research.service_only=True` 严格 fail-closed 403 `handoff_identity_required`；仅在纯本机单主常驻回环场景解析为 `PrincipalContext(principal_id="local_primary", is_admin=True, is_primary=True, auth_source="local_resident")`；
  - `upload_principal` 对 `local_resident` 返回 `None`，且受控交付守卫（`_guard_editor_preview`、`_verify_origin`、`_controlled_pdf`）显式拒绝 `local_resident`，防止合成主身份穿透受控交付边界。
- **FinGPT 转为报告错误提示与端到端回归（`app/research_web/ui_frontend/src/FinGPTTerminal.tsx`、`tests/research_web/test_multiuser_gateway.py`）**：
  - 在 `handlePromoteToReport` 中安全防护 `null` JSON 响应体并解析结构化 `{error: {code, message}}` 与字符串错误，将 `primary_administrator_required`、`explicit_user_action_required`、`handoff_identity_required` 映射为清晰中文提示；
  - 扩充回归测试覆盖普通成员 403、次级管理员 403、主管理员 `POST/GET` 交接 201/200、`pool.service_only=True` / `pool.config.service_only=True` / 有 key 非 `service_only` 租户 fail-closed 403，以及 `resolve_request_principal` 与受控交付守卫的全部边界用例。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅调整 multiuser/gateway.py 中报告草稿交接路由在 service_only=False 常驻直连模式与 service_only=True 受管桥接模式之间的分发条件，保持非主管理员 403 边界、签名挑战桥接与进程拓扑不变。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"仅在 draft_handoff.py 的 resolve_request_principal 中补充纯本机单主常驻模式的 local_resident 主身份解析，并在 report_workflow_routes.py 的 upload_principal 中保持本地上传回执语义，未新增路由、持久化结构或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在 FinGPTTerminal.tsx 的 handlePromoteToReport 中补充后端结构化错误码到中文提示的映射并重编译 shell-dist，不改变组件结构、路由或样式令牌。","diagrams":[]} -->
