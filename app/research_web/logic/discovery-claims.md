# 情报待办转主张

用户明确操作 `POST /api/research/logic/discovery-claims`，请求头 `X-Research-User-Action: ?1`。提交候选 `event_id`、分组 `group_id`、当前待办 `task_id`、归档 `version`、已有实体 `target_id`、研究员的 `title` 与 `body`。可选 `verify_metric` 为 `gross_margin_two_increases`，默认关闭。仅允许当前账号有效授权、证据完整的开放待办。核对的是最近一次服务端采集的归档，执行时不联网刷新。

每个待办关联一条 `intel_` 前缀主张。冻结来源见 `metrics_snapshot._discovery`，已读与处理状态保持不变。先提交 SQLite，再将 `claim_id` 回写待办并递增事件修订号。若收到 `503 discovery_claim_link_pending`，原请求重试会重新检查权限和来源，补写关联并返回当前主张。已撤权返回 403，来源更正、待办变化或请求冲突返回 409，已写入的研究判断保留。历史主张不因撤权或更正自动改写。后续条件检查与人工复核沿用 Logic 接口。
