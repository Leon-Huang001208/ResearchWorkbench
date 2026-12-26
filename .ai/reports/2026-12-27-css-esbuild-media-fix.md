# 修复 `phase3-skills-reports.css` 重复 `@media (pointer: coarse)` 引发的 esbuild 压缩告警

macOS 前端样式修复（分支 `fix/css-esbuild-media-warning`，基于 `origin/master` `1e2731875d84da0fb786d876ba8a9320d785b838`）。

## 改动要点

- **`app/research_web/ui_frontend/src/styles/phase3-skills-reports.css`**：清理历史上误插入在 `:root[data-theme='light'][data-glass='solid']` 与 `.rwb-connector-empty` 之间的重复 `@media (pointer: coarse)` 代码块（上方第 2679–2690 行已完整保留原 `@media (pointer: coarse)` 规则），还原 `:root[data-theme='light'][data-glass='solid'] .rwb-connector-empty` 完整选择器，消除 Vite/`esbuild` CSS 压缩 `Unexpected "@media"` 告警。
- **`app/research_web/ui_frontend/src/styles/fingpt-terminal.css`**：将 `.fg-memory-recall` 中未定义且无回退值的 `var(--shadow-xs)` 修正为标准 `var(--shadow-sm)`，修复 `test_css_custom_properties_resolve` 检查。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅修复单个既有前端 CSS 样式文件中的错位选择器与重复 @media 片段，未改动组件接口、后端路由、依赖或运行边界。","diagrams":[]} -->
