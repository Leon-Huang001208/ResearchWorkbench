# 移除表格复制按钮重复 Tooltip 与静置报告草稿空闲语义修复

macOS 最小修复（分支 `fix/table-copy-tooltip-and-editing-idle`，基线 `origin/master` `9d2a31ccb`）。详情见 [Research Web 前端](../../docs/research-web-ui.md) 与 [研究协议、执行状态与恢复](../../docs/architecture/research-web/02-research-runtime.md)。

## 改动要点

1. **Markdown 表格复制按钮去重提示（`app/research_web/ui_frontend/src/workspace-utils.tsx`）**：
   - `.rwb-md-table-copy` 已自带图标与可见文案「复制表格 / 已复制」，移除其上重复的 `data-tooltip`，消除悬停时气泡遮挡右下角数据并呈现双按钮的问题。
2. **报告静置编辑草稿空闲判定（`app/research_web/main.py`）**：
   - 将报告工作流静态草稿状态 `editing` 纳入 `_TERMINAL_REPORTS`，在无活跃 `runtime.tasks` / `studio.tasks`、无锁且无执行/等待中运行记录时，静置草稿不再阻断 `rwb resident deploy` 或触发 `_preview_report_activity` 未知态。
3. **测试与治理同步**：
   - 更新 `tests/javascript/research_web_fingpt_v3_m4.test.mjs` 与 `tests/research_web/test_resident.py`，同步 `docs/research-web-ui.md`、`docs/architecture/research-web/02-research-runtime.md` 与 `docs/architecture/research-web/readme-review.json`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅移除 workspace-utils.tsx 中 Markdown 表格可见复制按钮上与文案重复的 data-tooltip 属性，不改变组件接口、路由、样式令牌或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"仅将静态报告草稿状态 editing 加入 app/research_web/main.py 的 _TERMINAL_REPORTS 空闲判定集合，保持全部活跃任务、锁、执行中与外部等待中运行记录的失败关闭语义不变，不新增接口、进程或依赖。","diagrams":[]} -->
