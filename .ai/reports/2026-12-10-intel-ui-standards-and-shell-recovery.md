# 情报模块 UI/UX 深度优化、UI_STANDARDS 对齐与壳层恢复收口报告（2026-12-10）

- **范围**：
  1. **前端 UI 规范（`UI_STANDARDS.md`）与视觉红线**：
     - 登记根目录 `UI_STANDARDS.md` 为权威前端 UI 工程规范，明确禁用卡片/摘要框/列表行左侧彩色粗竖条或 `::before` 彩色强调条；清除 `phase3-intel.css` 全部 5 处左侧彩边，修复 `phase3-skills-reports.css` 中「导入技能」主按钮（`.rwb-skills-btn-primary`）悬停 `border: 0` 导致的 2px 变形。
  2. **情报模块 4 页（实时资讯 / 热点洞察 / 事件日历 / 研究洞察）深度精炼**：
     - 统一复用 `<StateView>`、`<SafeMarkdown>` 与全局 `data-tooltip`；清理 `SearchWorkspaceView` 死状态 `assetInput` 与无正文抽屉重复提示；严格采用 `var(--glass-ease)` 与纯 `transform`/`opacity` 合成层动画（移除四象限节点 `left`/`top` 布局过渡、`animation-fill-mode: backwards`、双轨 `prefers-reduced-motion` + `:root[data-motion='reduced']`、`tabular-nums` 等宽数字与 `48rem` 阅读行宽）。
  3. **后端高信噪比补齐**：
     - `calendar_insights.py` 扩展 120+ 项宏观指标与央行讲话中文映射（保留 `original_title`）并去除模板废话摘要；`research_insights.py` 接入知丘卖方研报与路演纪要，修正 `zhiqiu_report`（`view="detail"`）与 `zhiqiu_meeting`（`view="meeting_detail", report_id`）详情读取契约，降权无摘要噪声并统一北京时区。
  4. **浏览器端旧版降级分支彻底收口**：
     - `app/research_web/ui/app.mjs` 将 `shell-dist` 重试探活由 `HEAD`（FastAPI 静态路由返回 404）改为 `GET` + `Range: bytes=0-0`（最多 3 次递增退避重试）；真实浏览器下若仍未就绪仅展示自动恢复提示页（每 2 秒探活就绪后自动重载），不再渲染旧版降级页面。
- **架构影响核查**：未新增进程、未新增依赖、未更改公开 API 路由或存储格式，未触动桌面端。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Aligned Intel Hub 4 pages and skills primary button hover state with UI_STANDARDS.md (zero colored left accent borders, GPU-only motion, dual reduced-motion, StateView/SafeMarkdown reuse) and replaced browser legacy shell fallback in app.mjs with Range GET retry plus auto-recovering update view without changing routes or storage.","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"Integrated live Zhiqiu sell-side reports and meeting transcripts into research_insights.py with fixed report_id/view detail contracts, Beijing timezone normalization, and low-signal demotion without altering DataHub schema or public routes.","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"Expanded macro indicator and central-bank speech Chinese localization with original_title preservation in calendar_insights.py without changing calendar API paths or storage schema.","diagrams":[]} -->
