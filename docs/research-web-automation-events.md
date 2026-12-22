# 自动化业务事件

业务模块在同一账号 Host 内用 `EventJournal(store).publish(BusinessEvent(...))` 发布公告、数据或研究更新。只传稳定标识，不传原文、凭据或收件人。来源、类型、对象和修订号共同标识一次事实，首次发布冻结订阅集合。更正须使用新修订号。派生事件同时传父事件 ID 与规则 ID，重复规则或超过 16 层时单独保存拦截原因和路径，不分配订阅。

`GET /api/research/automations/events?offset=0&limit=30` 按登记倒序返回 items 与 total，每页至多 100 条。沿原 Automation 开关和租户限制。账号 Store 首次写入时增加 automation_events 键，无数据库迁移。适合单 Host 低频事件，尚无跨进程租约、自动归档或高频流接入。

专业执行方使用 `transition(event_id, subscriber, action, attempt)`。archive、analysis、notify 分别从 pending 第 0 次开始，claim 后次数加一，只有匹配当前次数的 running 可 succeed 或 fail。执行方须自行核对外部回执，结果未知保留 running。明确失败后，用户可带 `X-Research-User-Action: ?1` 和 JSON `{"attempt":1}` 请求 `POST /api/research/automations/events/{event_id}/{subscriber}/retry`。202 仅表示该订阅回到 pending，冲突返回 409。当前未接真实生产者和消费进程，不触发采集、推理或通知。
