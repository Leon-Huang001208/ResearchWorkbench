# 自动化报告更正窗口

R34 的账号内 Host 接口。`CorrectionWindow` 仅维护更正与复核依据，未挂接生产渠道、用户分析请求、定时任务或受控链接。Delivery 负责链接及原发送事实，System 负责授权，Knowledge 与报告端提供可信引用证据。

## 可信输入

- 一个账号一个 Store。可信更正消费方在入队前也要按每份可能受影响的定稿执行 `observe(report_run_id, correction_id, source_kind=..., source_id=..., old_version=...)`。无法排除时也登记。相同事件重放幂等，同编号不同来源持续阻断。保存失败须停止本次流程并重放可信事件。未登记事件无法由本模块推断。
- `bindings(execution_id, channel_id)` 从执行时冻结的数据返回唯一 `Binding`。核对原账号、主体、报告运行编号、定稿版本 SHA256、原批准摘要、执行编号、目标、渠道和修订。旧 Automation 的 revision 使用渠道摘要。时刻均为 UTC Unix 秒，窗口左闭右开，预批宽限终点不能超过批准有效期实际生效。重批需要新的批准摘要。当前请求不得补录历史绑定。
- `resolve(Report, correction_id)` 由 Host 在当前账号内查证。`Report` 包含 principal_id、run_id（原 report_run_id）、version_sha256、approval_digest。可信适配器返回 `Impact`，追加 correction_id、source_kind、source_id、old_version、reason、citation_ids（仅允许可见编号的元组）、evidence_id、complete、disputed、result。直接和衍生命中均为 hit，缺失或无法排除为 unknown。只有逐项完整 excluded 才可恢复。用户分析、可见范围过滤后的空列表及缺少来源版本不构成完整性证明。确认内容已变须另建版本重新批准。
- 分歧仅在完整 excluded 上由已认证操作者调用 `sign(report, key, evidence_id, actor, reason)`。签署和复用均要求 `authorize('review', actor, impact)` 明确返回 True。签署绑定原证据、批准与主体。原批准人身份不提供复核权。`authorize('deliver', None, binding)` 每次须复核原授权、许可、收件人、摘要和时效。失败或超期转人工。回调从可信服务读取，禁止回写本模块。

## 领取与发送边界

`check(execution_id, channel_id)` 只给建议。仅 eligible 可继续原领取流程，由原宿主互斥领取，复查目标并保存原尝试。仅在该次现场连接的发前回调内以 `active_attempt` 传正在发送的原编号，再次检查，只有 content_clear 表示通过内容检查。重启不得由旧 sending 恢复现场回调。调用方仍需原许可、预算、时效和发前校验。

只读原 `automation_runs`。Operations 使用 `delivery_targets[channel_id].attempts`，旧 Automation 使用 `delivery_receipts[channel_id]`。同渠道账冲突、绑定歧义或缺失返回 verify。未知、发送中及所有受理、送达、签收摘要（含旧版归并后的 delivered）只用 `lookup(execution_id, channel_id, attempt_id)` 查原权威事实。由原宿主核对执行时范围、批准、尝试历史和回执时间，无定论或等级倒退保持 verify。accepted、delivered、signed 逐级判定是否达到 required，recorded 即使未达标也不自动重发。不得将这些建议写回为真实送达。

单 Host 在 Store 写锁内保存 `automation_correction_evidence`。停用前先停相关领取和发前调用，保留证据及原账，旧代码不能执行新暂停约束。
