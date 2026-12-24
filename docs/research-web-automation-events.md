# 自动化业务事件

业务模块在同一账号 Host 内用 `EventJournal(store).publish(BusinessEvent(...))` 发布公告、数据或研究更新。只传稳定标识，不传原文、凭据或收件人。来源、类型、对象和修订号共同标识一次事实，首次发布冻结订阅集合。更正须使用新修订号。派生事件同时传父事件 ID 与规则 ID，重复规则或超过 16 层时单独保存拦截原因和路径，不分配订阅。

`GET /api/research/automations/events?offset=0&limit=30` 按登记倒序返回 items 与 total，每页至多 100 条。沿原 Automation 开关和租户限制。账号 Store 首次写入时增加 automation_events 键，无数据库迁移。适合单 Host 低频事件，尚无跨进程租约、自动归档或高频流接入。

专业执行方使用 `transition(event_id, subscriber, action, attempt)`。archive、analysis、notify 分别从 pending 第 0 次开始，claim 后次数加一，只有匹配当前次数的 running 可 succeed 或 fail。执行方须自行核对外部回执，结果未知保留 running。明确失败后，用户可带 `X-Research-User-Action: ?1` 和 JSON `{"attempt":1}` 请求 `POST /api/research/automations/events/{event_id}/{subscriber}/retry`。202 仅表示该订阅回到 pending，冲突返回 409。当前未接真实生产者和消费进程，不触发采集、推理或通知。

## 订阅前置条件

R26 主问题 2、5 和补充问题 2、7。发布者可用 `dependencies` 为各个订阅指定必须全部成功的前置订阅。下面的通知同时等待当前事件的分析和已登记事件的归档。

```python
journal.publish(BusinessEvent(
    kind="research_update", source="research", object_id="report-1", revision="v1",
    subscribers=["analysis", "notify"],
    dependencies={"notify": [
        {"subscriber": "analysis"},
        {"event_id": earlier_event_id, "subscriber": "archive"},
    ]},
))
```

省略 `event_id` 表示同一事件。跨事件引用只能指向本账号已有事件的有效订阅，不能引用被拦截的事件。禁止重复依赖、自依赖和循环。未声明依赖的订阅及历史记录沿用独立领取规则。依赖在首次发布时冻结，顺序无关。相同业务身份重放时增加、减少或更换依赖返回 409 `dependency_conflict`。确有更正时使用新修订号。

`claim` 与前置检查在同一 Store 写锁内完成。前置订阅尚未成功时返回 409 `dependency_pending`，下游保持 pending 且不消耗尝试次数。前置失败后只重试失败项，成功后消费方再次领取下游。事件中心不会自行调度或发送通知。订阅成功仅表示该消费方确认完成，不能代替 DataHub 的业务就绪、时效或权限检查。回退到不认识依赖的版本前，先暂停相关消费者，避免旧代码忽略等待条件。
