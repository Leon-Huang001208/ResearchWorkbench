# 成果交付中心 · 任务和单件检索

在已完成账号隔离的 Research Web 实例注册 `delivery_center.router`。使用 `GET /api/research/delivery-center`，可传 `q`、`view=tasks|files` 和 `status=all|draft|final|missing`。结果按收据检查时间倒序。仅覆盖声明格式的会话收据和有会话绑定的报告。文件通过核验仅表示收据和当前内容匹配。定稿以报告运行时重新核验正文、快照及附件绑定后的结果为准，不代表外发审批或送达。

挂载 `DeliveryCenter` 时传入当前 `accountId`、项目日志函数 `log` 和 `openSource`。后者按 session 的 id 打开原会话，按 report 的 workflow 和 id 打开原运行，使用原模块鉴权入口。页面在跳转前重新请求 `GET /api/research/delivery-center/{task_id}`。被删除、来源失效或撤权统一返回 404。无新预览、下载或发送接口。报告要求绑定主管理员与正文读取权，工作簿另外检查。仅获单文件或章节授权的报告暂不展示。受限租户模式排除绑定报告，已有任务链接返回 404。受限服务模式不扩展路由白名单。

模块测试见 `tests/research_web/test_delivery_center.py`。共享注册、导航、浏览器验收和安装 CI 在父任务进行。

在 `main.py` 的 `create_app` 路由注册区使用 `app.include_router(router)`，在 `ui_frontend/src/entry.tsx` 导出组件，在 `ui/core.mjs` 和 `ui/navigation-catalog.mjs` 注册页面，由 `ui/app.mjs` 传参。会话从当前账号活动会话列表按 id 查找，调用 `researchSessionPage(session)` 生成 `#/{page}?session={id}`。报告在 `canUseReportWorkflows` 通过后进入 `#/reports/{workflow}?tab=production&run={id}`，参数需编码。身份不一致或会话不存在则拒绝打开并刷新。禁止用浏览器指定的报告主体替代后端身份。

> **2026-12-25 V3-M1 去内置化**：`delivery_center.py` 移除已删除的 `qa_execution.retired` 依赖，交付中心沿用外置 Harness 与冻结产物边界。
