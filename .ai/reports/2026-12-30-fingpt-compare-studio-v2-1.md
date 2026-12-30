# 2026-12-30 FinGPT `/compare` Studio V2.1 视觉打磨与量化升级

- 宿主平台：macOS（Mac mini），任务类型：功能开发
- 本平台验收范围：macOS 本地 UI 构建/Token/文档/架构门禁、Python 与 JS 自动化测试、`18088` Chrome 实时双主题实测，以及适用 GitHub CI（`check` / `checks` / `Clean Web install (macos-15)`）；Windows / Linux 原生及对应平台 CI 保持 `NOT_RUN`。

## 变更摘要

1. **后端量化精度与实证补齐（`app/research_web/fingpt_harness/compare_prefetch.py`）**
   - 分年度残年标注：`annual_returns[]` 新增 `trading_days`、`is_partial`、`label_suffix`（首年不足 15 日标 `N日` 或 `MM-DD起`，末年未满全年标 `今年以来` 或 `至MM-DD`，完整自然年为 `None`）。
   - 基准超额与风险因子：存在 `benchmark` 时，按严格重叠交易日收益派生 `excess_return_pct`、`beta`、`information_ratio`（不足 20 交易日或零方差严格置 `None`），写入 `assets[]` 并仅在存在基准时追加 3 行至 `metrics[]`（`group="risk"`）。
   - 真实资产负债率补齐：当 WorkDisk `financial_records_pit` 缺资产负债率时，通过 DataHub 内部查询回退 `akshare` 同花顺财务摘要补齐真实 `debt_to_asset_pct`（1 小时有界 TTL 缓存，不可得严格返回 `None`）。
   - 相对强弱曲线：核验后端 900 采样点 0 空值并补充有限/正值防御守卫（视觉断点根因为前端参考线不透明 `<rect>` 遮挡）。
2. **前端瑞士极简图表、顶栏减负与 2× PNG 导出（`FinGPTInteractiveChart.tsx`、`FinGPTCompareCard.tsx`、`fingpt-m2-types.ts`、`compare-card.css`）**
   - 规整 Y 轴刻度（`1/2/2.5/5 × 10^n`）并对正值域视图硬钳位 `>= 0`；新增无框内联 `线性 | 对数` 坐标切换；折线图参考线移至数据路径之前且嵌入式折线图省略不透明遮挡底框，彻底消除「基期 100」遮挡相对强弱曲线。
   - 顶栏移除 7 个并排区间按钮，统一为 `YY-MM-DD ~ YY-MM-DD (N日) ▾` 触发器打开含预设与中文日历浮层；`分年度` 表格及 CSV 显示残年标注；`核心矩阵` 与 CSV 支持 `excess_return_pct`/`beta`/`information_ratio`；新增零依赖 2× HiDPI `PNG` 图表导出（随 Light/Dark `--canvas` 主题底色）。

## 独立评审记录

### UI 独立评审（`ui`）
- 规范对齐：`compare-card.css` 0 裸 `px > 3px`、0 裸 `#hex`、`check_ui_tokens.mjs` 保持 0 新增违规，0 原生 `title=` 属性（统一 `data-tooltip`）；Light/Dark 主题下规整刻度、对数坐标、参考线绘制层级与 2× PNG 导出底色保持一致。

### FinGPT / AlphaDesk QA 独立评审（`alphadesk-qa`）
- 边界与口径核验：残年判定、基准重叠日收益 Alpha/Beta/IR（`<20` 日与零方差守卫）、资产负债率 THS 回退（严守 DataHub `execute_internal_business_query` 与 `None` 防伪造）均已通过单元测试及 5 年 3 股 + 沪深 300 实时验证，且零违背 `test_ci_scope.py` AST 导入约束。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPTInteractiveChart、FinGPTCompareCard、fingpt-m2-types 与 compare-card.css 内升级 Y 轴规整刻度、对数坐标、顶栏日期浮层与 2x PNG 导出，不新增路由、独立服务或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 app/research_web/fingpt_harness/compare_prefetch.py 内扩展 V2.1 分年度残年标注、基准 Alpha/Beta/IR 与资产负债率 DataHub 回退查询，不改变 HTTP 路由、执行器边界、存储结构或外部依赖。","diagrams":[]} -->
