# 情报待办转主张

用户明确操作 `POST /api/research/logic/discovery-claims`，请求头 `X-Research-User-Action: ?1`。提交候选 `event_id`、分组 `group_id`、当前待办 `task_id`、归档 `version`、已有实体 `target_id`、研究员的 `title` 与 `body`。可选 `verify_metric` 为 `gross_margin_two_increases`，默认关闭。仅允许当前账号有效授权、证据完整的开放待办。核对的是最近一次服务端采集的归档，执行时不联网刷新。

每个待办关联一条 `intel_` 前缀主张。冻结来源见 `metrics_snapshot._discovery`，已读与处理状态保持不变。先提交 SQLite，再将 `claim_id` 回写待办并递增事件修订号。若收到 `503 discovery_claim_link_pending`，原请求重试会重新检查权限和来源，补写关联并返回当前主张。已撤权返回 403，来源更正、待办变化或请求冲突返回 409，已写入的研究判断保留。历史主张不因撤权或更正自动改写。后续条件检查与人工复核沿用 Logic 接口。

## 条件检查与人工复核

`intel_` 主张的条件检查在读取 PIT 前核对当前账号下的分组授权、开放待办、双向关联、规则和冻结来源。取数期间不持有账号锁。提交观察和人工复核时，先取得账号写锁，再进入 Logic 事务重验。撤权或原分组不可用返回 `403 discovery_claim_denied`。回写未完成、归档更正、证据失效或待办被替换返回 `409 discovery_claim_conflict`。回写中断时按上文重试原请求。重新授权产生新待办时，旧主张仅保留历史判断和复核记录，不能用新待办批准旧观察。标的扫描跳过无效关联的主张，继续处理其他主张。

同一归档重复采集和原请求重放沿用原关联。条件观察未变化时不重新打开复核。条件变化保留原判断，必须按最新 `review_version` 提交决定和理由。重复或过期的复核返回 `409 logic_review_conflict`。上述授权限定情报驱动的条件和复核操作，历史判断的账号内读取、普通编辑及其他主张的权限沿用原规则。

若关联失效时仍有待复核观察，账号内研究员可在原 `POST /api/research/logic/claims/{claim_id}/review` 显式提交 `decision=archive_invalid`、当前 `expected_version` 和非空 `reason`，不得附带 `revised_body`。仅失效的情报主张可用。该操作将观察与原因存入 `condition.archived_invalid`，清除待复核标记，保留原判断、状态理由和裁决历史，不批准旧观察。随后可以普通编辑。有效关联、普通主张、重复退出和旧版本均返回 409。若原关联恢复有效，再次检查须重新复核。

手动检查和自动扫描在 PIT 取数前读取主张版本。每次条件观察提交递增单调 `check_seq` 并计入 `review_version`；若取数期间主张发生变化，提交时返回 `409 logic_review_conflict`，调用方需重新检查。与当前有效观察相同的结果直接复用，不重复打开复核。
