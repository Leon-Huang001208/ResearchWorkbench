# Reports Home & Document Studio UI/UX Overhaul (2026-12-31)

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"报告首页与文档工作室交互升级完全在既有 app/research_web/ui_frontend/ React 壳层内完成，复用既有路由、组件原语与状态流，未新增服务、端口、外部依赖或持久化边界。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"app/research_web/report_workflows/ 仅做 Companion 流式 JSON Unicode 解码、ppt_replace_text 归一化与本地 CLI 取消清理加固，复用既有 HTTP/SSE 路由与权限边界，无新增路由、存储或进程边界。","diagrams":[]} -->

## Scope & Structure Decision

- **groups**: `ui`, `report-workflows`
- **structure**: `unchanged`
- **Summary**:
  1. Reports Home (`ReportDesk.tsx`, `ReportsWorkspace.tsx`, `reports.css`): full-width 5-column aligned table & 4-column grouped gallery, inline top-left status tabs, accurate `定期系列` vs `专题报告` classification, always-discoverable `⋯` row/card menu wired to existing rename/delete endpoints with `GlassModal` confirmation.
  2. Document Studio (`ReportEditor.tsx`, `ReportReaderCanvas.tsx`, `PlaceholderRulePanel.tsx`, `ReportClaudeSidebar.tsx`, `FinGPTRichComposer.tsx`, `report-editor.css`): centered 3-column topbar, borderless split-view icon with bidirectional scroll sync, instant cached file switcher, streamlined rule panel, native Plan-style command tokens, and focused Review/Delivery tabs.
  3. Companion backend (`office_companion.py`, `office_edits.py`, `agent_executors.py`): streaming `\uXXXX` escape decoding, `ppt_replace_text` normalization, and cancel-path subprocess kill escalation.
  4. Synced `UI_STANDARDS.md`, `docs/research-web-ui.md`, `docs/generated/py_file_index.md`, and `docs/architecture/research-web/readme-review.json`.

## Verification (Mac mini / macOS)

- `python scripts/dev_preview.py build-ui --json`, `node scripts/check_ui_tokens.mjs`, `node --test tests/javascript/research_web*.test.mjs`.
- `ruff check`, `black --check`, `isort --check-only`, `pytest tests/research_web/test_report_phase2_office_addin.py tests/research_web/test_report_workflows.py`.
- `node scripts/check_documentation_governance.mjs`, `python scripts/generate_py_file_index.py --check`, `python scripts/check_layer_boundaries.py`, `python scripts/check_doc_health.py --enforce-ratchet`, `python scripts/check_dependency_hygiene.py`, `node .agents/project-constraints.mjs --base origin/master`.
- Windows / Linux native & CI remain `NOT_RUN`.
