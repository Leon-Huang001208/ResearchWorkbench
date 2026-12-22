# 逻辑主张与复核

资产服务在当前账号内调用 `logic.create_asset_claim(body, asset_scope=ref.model_dump(mode='json'), space_id=space_id, authorize=authorize)`。每次按当前账号、用途、空间、笔记重验权限与映射，闭包 `authorize(space_id)` 必须返回 True。仅接受已匹配的 R29-AssetRef-v1。`target_id` 指已存在标的，`intake_batch_id` 为稳定笔记 ID。同一空间重试返回已编辑的主张，原始请求或冻结引用变化返回 409。资产保存返回的 `id`。普通投料不按批次去重。未新增数据库表。

实体主张以 `verify_metric=gross_margin_two_increases` 显式启用规则。自动更新标的的扫描或 `POST /api/research/logic/claims/{claim_id}/condition` 比较最近三个连续财报期的 PIT 毛利率百分比，按可用时点排除未来版本后取数，无时区按 UTC 解释，沿用指标原有口径，不换算单季。缺期、缺来源、缺可用时间或缺值返回 `insufficient`，连续两次严格增长为 `met`，否则 `unmet`。条件变化保留判断并设置 `needs_review`，支持与反对区间及各期来源见 `condition.observation`。

`POST /api/research/logic/claims/{claim_id}/review` 提交 `expected_version`（读取 `review_version`）、`reason` 和 `decision`。`maintain` 保持结论，`revise` 另传 `revised_body` 并重新打开，`withdraw` 撤回。历史记录保留当时的观察与原文。两个 POST 都要求 `X-Research-User-Action: ?1`。没有新增后台轮询、模型或外发。

同一财报期最新毛利率在同一可用时刻出现不同值，或该时刻的记录跨越 48 行上限时，保留缺口，不回退到旧值。同刻同值按非空来源名称升序稳定引用。复核只识别服务写入的 `_rwb_logic_condition_v1` 结构。历史 `_condition` 数据保留，不阻止普通编辑。空间授权约束笔记提升与重试，账号内已生成的独立主张仍按 Logic 的账号权限读取。
