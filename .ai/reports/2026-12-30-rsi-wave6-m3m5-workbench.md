# RSI Wave 6 步骤 2–7 壳层统一与 M2–M5 量化可视化工作台集成复核（2026-12-30）

2026-12-30，macOS 集成 RSI Wave 6 三轨纯前端视觉与交互重塑：Track 1 步骤 2–7 统一壳层、项目列表编辑行与 M2-B 研究员级数据覆盖矩阵（`ResearchRsi.tsx`、`RsiCoverageMatrix.tsx`、`research-rsi.css`），Track 2 M3「策略复现」交互仓位时序曲线、五维度触发图与量化 KPI 带（`RsiReproductionCompare.tsx`、`rsi-workbench-m2m4.css`），Track 3 M5「回测验证」4 序列交互净值曲线、量化 KPI 带、单行紧凑配置条与纯中文归因（`RsiBacktestPanel.tsx`、`rsi-workbench-m5m7.css`），并补充三套回归单测与真实广发研报 + WorkDisk PIT 湖隔离端到端视觉验收。

## 结构决策

- **步骤 2–7 壳层统一与项目入口降噪**：`ResearchRsi.tsx` 将步骤 2–7 统一为首行阶段步进条 + 阶段主 CTA（含内联操作抽屉 `.rsi-inline-action-panel`，空态自动展开）、步骤 4 精简复核摘要及底部统一折叠 `.rsi-utility-footer`（收纳 `<Results>`、次级表单与停止恢复）；项目入口改为极简细线编辑行，清理标题并把原文件名/UUID/版本哈希沉入 `data-tooltip`，保留 `data-draft-id` 契约。
- **M2-B 研究员级覆盖矩阵诊断**：`RsiCoverageMatrix.tsx` 新增 `formatCoverageFieldLabel`（12 类中文化投研指标映射）与 `summarizeCoverageReadiness` 就绪度诊断条（`data-rsi-coverage-readiness`），保留 `data-coverage-kpi` 契约并将时点/事后提示转为清晰中文文案。
- **M3/M5 确定性交互活图与诚实失败关闭**：`RsiReproductionCompare.tsx` 与 `RsiBacktestPanel.tsx` 复用既有 `<FinGPTInteractiveChart>`，分别落地 `buildReproductionPositionChartSpec`（月度仓位曲线 + 广发五维度触发统计双视图）与 `buildBacktestEquityChartSpec`（4 序列归一化/人民币双视图净值曲线 + 持久化回放回退），不足 2 个有限实测点时严格返回 `null`、最大回撤与缺失指标渲染 `--`，绝不伪造曲线或序列；全部样式保持 0 新增裸 `px`/色值违规。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"纯前端 UI 视觉与交互重塑，在既有 RSI 工作台组件与样式表中复用既有 API 与 FinGPTInteractiveChart，未新增顶层路由、后端接口、持久化表、第三方依赖或进程边界。","diagrams":[]} -->
