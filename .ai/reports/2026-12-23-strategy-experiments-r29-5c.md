# 策略正式实验锁定、PIT 可复现与 Harness 核验契约（R29.5 C）

`app/research_web/strategy_experiments.py` 将工作草稿与正式策略实验彻底分离。工作草稿（`ExperimentDraft`）可随上游市场观察池（`shared_watchlists.py`）和 Logic OS 主张持续迭代，不改变任何已冻结的历史正式实验。

正式实验（`FormalExperimentRun`）不可变锁定全部 6 项输入：主张版本（`claims`，保留上游 `review_state` 标示而不改主张判断）、规则映射（`rule_mappings`）、冻结样本快照（`sample`，可通过 `freeze_watchlist_sample` 从市场观察池冻结并校核 `membership_sha256`）、指标版本与公式摘要（`metrics`，内建 `risk.max_drawdown` 复用 `analytics_drawdown.MAX_DRAWDOWN` 及其源码摘要）、实验参数（`parameters`）与带时区 UTC 截断时点（`known_as_of`）。

历史区间评估严格执行 `max(published_at, known_at, observed_at?) <= known_as_of`；缺时区、缺时间、版本/单位失配及晚于 `known_as_of` 的修订均被排除。缺乏当时证据的区间明确标记 `status="irreproducible"`、`backfilled_with_current_data=False`，严禁拿现行或未来数据回填。`replay_experiment` 复算输入摘要、内建实现摘要与结果摘要，发现任何漂移或篡改即返回 `409 experiment_replay_mismatch`。修订始终通过 `revise_and_rerun` 创建关联 `parent_run_id` 的全新实验，并由 `compare_runs` 输出 6 项输入差异与可比区间差值（不可复现区间拒绝伪造差值）。

## 租户后端可信主体绑定与 Harness R29.8 衔接

网关 `request.state.user` 不跨进程传递，因此本模块**不读取 `request.state.user`**，也绝不接受客户端主体、伪造请求头或“责任人代授权”。

- **租户后端模式（`RWB_TENANT_MODE=1`）**：HTTP 入口 `resolve_authorized_principal(request)` 与同进程入口 `resolve_service_principal(gateway_key=...)` 均实时校验 `X-RWB-Tenant-Gateway-Key` / `gateway_key` 与受保护 `0600` 无 symlink 文件 `RWB_TENANT_GATEWAY_KEY_FILE` 的恒定时间匹配，并强制绑定进程级 `RWB_TENANT_USER`、`RWB_TENANT_WORKSPACE`（默认 `"research"`，对齐 `store.py`/`main.py`）与 `RWB_TENANT_GENERATION`；同时持久化并校验存储根 `bound_subject` 防跨租户串库。缺失、错配、代次变化、密钥撤权或主体覆盖均 fail-closed 返回 `403`。
- **公开核验接口**：`verify_experiment_access(store, *, principal, experiment_id, frozen_version, require_fully_reproducible=False, revocation_check=None) -> ExperimentAccessVerdict` 及只读端点 `GET /api/research/strategy-experiments/runs/{run_id}/verify`。在查库前与重放完成后执行双次租户绑定与 `revocation_check` 撤权复核；跨主体、跨空间与不存在实验统一返回 `visible=False, valid=False, reason="experiment_not_visible"` 且零元数据泄露。
- **边界**：研究与模拟专用（`research_only=True`, `trading_authorized=False`），无数据库迁移、无新依赖；网关共享改动与路由挂接由总控负责。
