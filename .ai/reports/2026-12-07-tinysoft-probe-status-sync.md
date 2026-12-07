# 天软连接状态同步与裸 UUID 密钥容错修复报告（2026-12-07）

- **范围**：
  1. **后端单源探测状态同步与陈旧错误清理**：`DataHub`（`app/research_web/datahub/__init__.py`）新增探测完成监听器机制并在单源探测完成后回调 `IntegrationCoordinator.record_data_probe()`（`app/research_web/integrations/coordinator.py`）持久化状态；`_data_statuses()` 改用 ISO 时间戳解析比较，并在配置指纹变更或最新探测结果更新时优先采纳匹配当前配置的最新结果、清除旧配置遗留的 `error_code`（保留撤回自动检测授权的既有 `stale` 合同）。
  2. **前端补刷 `integrations`**：`app/research_web/ui/source-connections.mjs` 与 `app/research_web/ui/app.mjs` 在保存配置、删除配置、迁移旧配置及单源测试连接后同步刷新 `integrations`，消除界面持续滞留旧故障横幅的问题。
  3. **天软 36 位裸 UUID 容错**：`app/research_web/datahub/providers_cjpy.py` 在 `_effective_token()` 自动为标准 36 位裸 UUID 补齐天软服务端要求的首尾 `{}`，并在 `_contains_secret()` 同时拦截带/不带花括号形式的反射。
- **架构影响核查**：仅修复既有 DataHub 单源探测、IntegrationCoordinator 状态聚合、前端刷新列表与天软 Token 规范化缺陷，未新增服务、路由、后台线程、外部依赖或存储介质，既有架构图无需重画。

Product-Progress: not-required — 本次为既有数据源探测状态同步与天软密钥格式容错缺陷修复，未新增面向用户的产品模块或路线图交付项。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Added integrations catalog reload after single-source probe, save, delete, and migration actions in existing UI controllers without changing shell layout, routing, or component ownership.","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"Added in-process probe completion listener on DataHub and bare UUID brace normalization in providers_cjpy without changing provider contracts, broker routing, or snapshot storage.","diagrams":[]} -->
<!-- architecture-review {"group":"integration-coordinator","structure":"unchanged","reason":"Synced single-source DataHub probe completions into IntegrationCoordinator records and fixed stale fingerprint/timestamp precedence in _data_statuses without changing coordinator persistence or batch topology.","diagrams":[]} -->
<!-- architecture-review {"group":"research-api-contract","structure":"unchanged","reason":"Preserved all existing HTTP routes and response schemas while keeping GET /api/research/integrations/status consistent with completed single-source probes.","diagrams":[]} -->
