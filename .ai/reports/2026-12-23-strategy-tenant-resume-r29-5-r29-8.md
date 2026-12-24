# 策略实验可信租户主体与 R29.8 项目恢复协调接口（R29.5 C × R29.8）

`app/research_web/strategy_experiment_access.py` 为 `strategy_experiments.verify_experiment_access` 与 R29.8 长期项目恢复（`project_plans.py` / `project_task_routes.py`）提供独立、零冲突的可信租户主体解析与脱敏核验适配层（不修改已冻结候选 `rwb-strategy-experiments-20261223` 或共享网关文件）。

## 真实跨进程安全边界

多用户部署中网关（`multiuser/gateway.py`）与各账户租户后端（`app/research_web/main.py`）运行在独立进程，网关 `request.state.user` 不会跨进程到达租户后端。本模块明确**不读取、不继承 `request.state.user`**，也拒绝任何客户端伪造头（`X-RWB-Tenant-User`、`X-RWB-Page-User`、`X-Workspace-Id`、`X-Delegated-By`、`X-Acting-As`）、请求体字段及项目计划 `owner` 文本代授权。

在 `RWB_TENANT_MODE=1` 下，`resolve_trusted_tenant_principal(request, *, revocation_check=None)` 实时校验 `X-RWB-Tenant-Gateway-Key` 与受保护 `0600` 无 symlink 的 `RWB_TENANT_GATEWAY_KEY_FILE` 恒定时间匹配，并强制绑定进程级 `RWB_TENANT_USER`、`RWB_TENANT_WORKSPACE`（缺省 `"research"`）、`RWB_TENANT_GENERATION` 与 `RWB_TENANT_MANAGER_INSTANCE`；异常 `RWB_TENANT_MODE`、缺失、错配、弱文件权限、密钥删除/轮换或代次漂移均 fail-closed 返回 `403`。

## 面向 R29.8 的公开稳定接口

- `resolve_trusted_tenant_principal(request, *, revocation_check=None) -> TrustedTenantPrincipal`
- `resolve_experiment_store(request, *, api_module=None)`（公开按根路径加锁缓存复用 `StrategyExperimentStore`，替代调用私有 `_resolve_store`）
- `verify_project_experiment_reference(request, *, experiment_id, frozen_version, require_fully_reproducible=False, revocation_check=None, api_module=None) -> ProjectExperimentResumeVerdict`（查库前、重放中、返回前执行实时租户绑定与撤权复核；仅返回脱敏裁决，绝不泄露受限实验标题、所有者或正文；存储 5xx 故障保留 503 上抛）
- `make_project_experiment_verifier(request, *, require_fully_reproducible=False, revocation_check=None, api_module=None) -> Callable[[Any], bool]`（直接适配 `ProjectPlan(..., verify=...)`，与 R29.8 契约一致）
