# RSI Wave 5 广发五维度红利模板、长研报分段提取与 M2 体验重塑集成复核（2026-12-30）

2026-12-30，macOS 集成 Wave 5 四轨实现：真实券商 PB 表述确认与长研报自动分页 AGY Neon 提取（`sources.py`、`evidence.py`）、广发五维度红利择时模板 `gf_five_dim_dividend` 与只读 WorkDisk PIT 湖操作员采集子命令（`strategy_templates.py`、`reproduction.py`、`scripts/rsi_monthly_ingest.py`）、五维度与 `chunk_pages` 前端控件（`rsi-model.ts`、`RsiFields.tsx`、`RsiReproductionCompare.tsx`、`rsi-workbench-m2m4.css`）及 M2「原文证据」研究员级 UI 重塑（`ResearchRsi.tsx`、`RsiEvidenceWorkbench.tsx`、`research-rsi.css`、`rsi-evidence-polish.css`）。

## 结构决策

- **长研报单次计费分段与提示词去噪**：`sources.py` 将 `harness://` 默认单段超时提升至 `180s`，对超过 `chunk_pages`（默认 4、允许 1..6）页的切片自动按序分段提取，首段前仅调用一次 `dispatch()` 防止重复扣费，合并按 `(page, kind, quote)` 去重并保留逐字偏移；提取提示词显式忽略页眉/页脚/页码/水印/乱码 OCR，限定 7 类规范 `kind` 并要求可读中文 `locator` 与 `rule`。
- **真实券商 PB 兼容与 `gf_five_dim_dividend` 模板**：`evidence.py` 与 `strategy_templates.py` 在保持既有失败关闭门禁的前提下，兼容真实券商研报 PB 分位表述与可选 `reduction`，新增五维度等权红利择时模板（宏观/估值/资金/波动复合/价量 MFI，缺字段失败关闭，支持子集与显式 `active_only_equal_weight`），并在 `scripts/rsi_monthly_ingest.py` 提供只读 WorkDisk（带 APFS UUID 校验）的 `ingest-workdisk-gf-dims` 显式操作员子命令。
- **M2 研究员级视觉重塑与原页 PNG 渲染**：新增账号鉴权隔离的只读原页渲染接口 `GET /api/research/research-drafts/{draft_id}/rsi/pages/{page}/image`（复用已锁定的 `pypdfium2` + `Pillow`，2200px 上限、`private, max-age=300`）；`ResearchRsi.tsx` 与 `RsiEvidenceWorkbench.tsx` 升级为 2 行紧凑流程步进头与主 CTA、全宽白底纸质 PNG 原页阅读器（支持 80%–200% 缩放与纯文本逐字高亮切换）、紧凑 2 行清单头、默认折叠原文摘录的高密度策略卡与一键即时确认；同步将 `test_rsi_gf_pb_and_chunking.py` 与 `test_rsi_gf_five_dim.py` 纳入 `FULL_CI_SELECTORS`（372→374）、权重表、`ci_scope.py` 与文档中心。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 RSI 前端页与 M2/M3 工作台内重构 M2 原文分屏布局、2 行流程步进头、全宽 PNG 纸质原页阅读器、高密度一键核验卡及五维度/分段参数控件，新增纯 Token 样式表 rsi-evidence-polish.css，未新增顶级导航、外部状态库或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_draft_routes.py 与 research_rsi 包内新增单条账号隔离只读路由 GET /{draft_id}/rsi/pages/{page}/image（复用已锁定 pypdfium2/Pillow）并扩展 gf_five_dim_dividend 模板、真实券商 PB 确认、长研报分段提取与只读 WorkDisk 采集子命令，已同步 04-api.md、architecture-map.json 与文档中心。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单、权重表与 ci_scope.py 中登记 test_rsi_gf_pb_and_chunking.py 与 test_rsi_gf_five_dim.py（372→374），同步单测与配额治理断言，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
