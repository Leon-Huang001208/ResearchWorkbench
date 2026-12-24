# 团队项目交接（R33.1B、3B）

本批仅交付内部交接服务。下文的 `KnowledgeTeamItems`、`TeamEvidenceIndex` 和 Automation `mark_handoff` 描述后续 Host 接入契约。当前候选未包含这些实现。知识服务初始化或读取发生 I/O 错误时返回 503，保留原交接修订，取消请求继续向上传播。

`app/research_web/multiuser/team_handoff.py` 提供服务端 `TeamHandoff`。Host 为当前已认证主体构造实例，注入所有成员共用、受保护的本机 SQLite 文件路径、同步 `current_actor()`、`directory(**scope)`、`permission(**key, actor_id, action)` 和 `mark_handoff(plan_id=...)`。此模块不建公开路由，不迁移现有账号库。未配置实际团队目录时不得以个人空间替代。

`scope` 为 `actor_id/team_id/project_id`。目录每次按当前权限只提供明确发布的团队事项，返回同名作用域与 `items`。每项有 `visibility=team`、五字段 `key`（`team_id/project_id/kind/object_id/version`）、`author_id`、可空 `owner_id` 和完整 `plan_ids`（确无计划时显式空列表）。版本必须稳定、不可复用。目录须从服务端核验主体与项目成员关系，未获权时拒绝。禁止从请求体传目录或枚举私人空间。只有另行批准公开的项目清单可生成缺口提示，私人项不提示。

知识项还要求目录提供当前绑定 `origin/user_id/workspace_id` 及每项 `sources`，遵循 Knowledge 的 `TeamEvidenceIndex`。注入 `knowledge=lambda index: KnowledgeTeamItems(host.knowledge, index)`。`index(**scope)` 仅供内部读取。`await inventory(**scope)` 按 `view` 过滤。`await decide(**key, actor_id=..., decision=..., revision=...)` 只复查目标证据。目录的权限或 ACL 版本可放在顶层，决策期间比较完整快照。Knowledge 无跨服务事务，最后一次远端检查至本地提交间仍可能撤权，执行前须另行核验资料权限。

`offer` 仅允许现任负责人发起，可传 `candidate_id`，缺省允许获权成员竞争领取。`accept/decline` 只能由本人执行。拒绝回到 `unassigned`。每次提交要求 `view` 和同名动作授权，指派及接受还检查接手人 `execute`。Host 按明确允许清单判断动作，仅严格 True 放行。重新发起与接受前先为所有关联计划同步调用 Automation 的 `mark_handoff`，成功返回 None，异常中止换人，保留已设标记。标记回调不得反向写交接库。决定在独立连接的 `BEGIN IMMEDIATE` 内逐项比较 revision 并追加事件，原作者与来源归属不变，审批历史仍留在 Delivery。

`read_assignment(**key, actor_id=...)` 返回 `state/assignee_id/revision`。只有 `accepted` 且当前仍获权的接手人可进入复核。`authorized(**key, actor_id=..., action=...)` 查询指定主体当前资格。`approval_current(**key, actor_id=..., approver_id=..., revision=...)` 只复核当前接手人和原审批人 `approve` 权限。原审批人必须来自可信审批记录。Delivery 仍须验证团队批准范围、原版本、收件人、内容、来源许可、渠道、有效期及回执，变化、缺失或个人批准须重审。交接不发件、不转凭据、不重写原审批或投递事实。
