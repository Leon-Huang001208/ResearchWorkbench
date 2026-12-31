# Dock Flyout Scrollbar & Subpixel Clipping Fix

## Summary
- Restored `.rwb-dock-flyout-viewport` in `app/research_web/ui_frontend/src/styles/shell.css` from `overflow-y: auto` (introduced in `2b1677a4c` before Wave 10 trimmed Dock menus to 1–5 items) back to `overflow: hidden`, eliminating the CSS `overflow-x: auto` double-scrollbar feedback loop.
- Updated `PrimaryRail.tsx` flyout height measurement from integer-truncated `offsetHeight` to `Math.ceil(getBoundingClientRect().height || offsetHeight)` to prevent subpixel clipping of flyout headers during glide transitions.
- Added regression coverage in `tests/javascript/research_web_rsi_wave10_nav_cleanup.test.mjs`.

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅修复现有左栏 PrimaryRail 悬浮菜单视口溢出与亚像素高度测量，不改变页面结构、路由、服务边界或依赖。","diagrams":[]} -->
