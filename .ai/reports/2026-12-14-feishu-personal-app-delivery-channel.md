# 飞书自建应用单聊（`feishu_app`）外发通知渠道验收说明

- **宿主平台**：`macOS`（24GB Mac mini）
- **任务类型**：`功能开发`（扩展现有 Automation 外发通知渠道支持飞书自建应用个人单聊）
- **本平台验收范围**：macOS Native 离线 Python/JS 契约、前端 `build-ui`、`check_ui_tokens` 与文档/架构约束；Windows/Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"仅在既有 app/research_web/automation/{models,channels,transport}.py 的 DeliveryChannelPut / DeliveryChannelStore / DeliveryTransport 内新增 feishu_app 渠道类型，复用既有机密凭据库、幂等/限流、PinnedHTTPSTransport 防 SSRF 与日志脱敏链路，未新增公开路由或改变自动化调度拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 app/research_web/ui_frontend/src/SettingsWorkbench.tsx 的通知渠道面板新增 feishu_app 表单分支与选项，复用现有 .rwb-sp-row / .rwb-sp-secret-input / SettingsSelect 组件与全局 Token，零新增 UI Token 裸值。","diagrams":[]} -->

## 改动与验证摘要
- 后端：`app/research_web/automation/{models,channels,transport}.py` 新增 `feishu_app` 类型，要求提供 `app_id`、`receive_id`（默认 `receive_id_type="open_id"`）与 `secret`（`app_secret`，编辑时留空沿用旧密）；全部敏感字段仅存本机加密凭据库，绝不写入 `index.json` 或回传前端；外发通过 `PinnedHTTPSTransport` 请求飞书官方 OpenAPI 换取 `tenant_access_token` 并单聊发送文本消息。
- 前端：`app/research_web/ui_frontend/src/SettingsWorkbench.tsx` 新增「飞书自建应用（单聊）」选项及表单校验。
- 回归：`tests/research_web/test_automation_{channels,transport}.py` 补充密钥隔离、编辑留空保密、OpenAPI 两步发送与非零业务码失败拦截测试。
