# 交付审批与恢复核对

`report_workflows.delivery_tracking` 是 Host 内部只读判断。调用者先校验当前账号、来源 ACL、实际附件字节、分组和格式风险，确认每个渠道在此执行中唯一对应一个目标。Host 须从执行当时的可信绑定为 `delivery_targets[channel_id]` 提供 `account` 和 `target_id`，不得从当前请求回填。缺少绑定只返回待查。共用同一渠道且无法分辨目标时不得套用该渠道回执。禁止传入浏览器自报的权限、成员、尝试或回执。

- 只有完成独立审批后才保存 `approve(current, now)` 的返回值。`current` 由可信服务组装，含账号 account、执行 execution_id、目标 target_id、渠道 channel_id 与 revision、完整成员标识 members、逐来源许可 sources、许可版本摘要 license_digest、事件摘要 event_sha256、目标证据要求 required、有效期 expires_at 和报告执行 manifest。仅支持已定稿且附件完整的版本，时间使用 Unix 秒。未能解析的群、缺失许可或来源拒绝均暂停。快照只保存字段摘要、生效时间与到期时间，仍需按账号保护。
- 发送前重新解析并执行 `assess(approval, current, now)`。blocked 表示不可沿用，reapproval 列出变化字段，unchanged 仅表示审批范围一致。使用 `track(approval, current, run, run_id, now)` 检查一次原运行的目标尝试。它不写入、不发件，也不代替发送端最后的授权与并发核对。
- `accepted`、`delivered`、`signed` 按事先指定的最低证据判断。签收不表示接受研究观点。缺失证据、受理未达标或未知须查证。仅明确未发送或未送达可以建议使用返回的最新 attempt_id 重试原目标，旧尝试存在不确定结果则禁止。执行端仍须在锁内核对最新尝试、权限和版本。未接真实查询、审批存储、生产渠道或公共路由。
