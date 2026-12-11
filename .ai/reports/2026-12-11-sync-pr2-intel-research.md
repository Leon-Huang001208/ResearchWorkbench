# 情报中心与深度研报洞察升级同步报告（2026-12-11）

- **范围**：
  1. **情报中心前端与视觉打磨（`IntelWorkspace.tsx`、`phase3-intel.css`、`UI_STANDARDS.md`）**：
     - 升级实时资讯 / 机构观点 / 热点洞察 / 研报公告与图表精读交互细节，去除多余左侧彩边并保持主题色一致性规范。
  2. **研报深度洞察与机构观点后端（`research_insights.py`、`discovery/opinions.py`、`discovery/routes.py`、`datahub/providers_zhiqiu.py`）**：
     - 补全机构观点详情（`GET /api/research/discovery/opinions/detail`）、研报 PDF 预览（`GET /api/research/discovery/research-docs/pdf/preview`）、DocQA（`POST /api/research/discovery/research-docs/docqa`）及研报图表检索/图片/Excel 下载端点（`/research-charts*`），完善知丘数据源适配并修复 `research_insights.py` 缓存常量引用。
  3. **CI 分片登记（`scripts/select_ci_pytest_shard.py`）**：
     - 登记新增 `tests/research_web/test_opinions.py` 至全量分片清单（302 -> 303），复用既有 4 路分片拓扑。
- **架构影响核查**：复用既有 FastAPI `discovery` 路由前缀、DataHub 知丘适配器与 React 情报工作台壳层，未新增进程、端口、数据库表或外部依赖。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Polished IntelWorkspace.tsx, phase3-intel.css, and UI_STANDARDS.md for discovery/opinions/hot/research-docs reading flows within existing React shell boundaries.","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"Enhanced providers_zhiqiu.py payload normalization and chart/attachment extraction within existing DataHub provider contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"Added read-only opinions detail, research PDF preview, research charts image/excel proxy, and DocQA endpoints under existing /api/research/discovery router and registered all routes in architecture-map.json.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered tests/research_web/test_opinions.py into scripts/select_ci_pytest_shard.py (302 -> 303) and synced selector count assertions without adding workflows, jobs, runners, or timeouts.","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"Documented 11 new query parameters for /api/research/discovery/research-docs* and /research-charts* in api_parameter_docs.py and synced api-reference.json (477 operations) without altering runtime auth or process boundaries.","diagrams":[]} -->
