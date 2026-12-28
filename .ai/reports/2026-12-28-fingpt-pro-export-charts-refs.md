# FinGPT 出版级报告导出：高 DPI 图表渲染、学术上标引用与结构化参考文献

macOS 功能迭代（分支 `feat/fingpt-pro-export-charts-refs`，基线 `origin/master` `b1abb5174`）。详情见 [FinGPT 模块说明](../../docs/research-web-ai-qa.md)。

## 改动要点

- **确定性高 DPI `.chart.json` 渲染器（`app/research_web/fingpt_harness/chart_renderer.py`）**：
  - 使用已安装的 `matplotlib` OO Agg 后端（`Figure` + `FigureCanvasAgg`，线程安全、零 `pyplot` 全局状态、零新增依赖），自动注册内置 `NotoSansSC-Regular.ttf` 并配置 macOS/Linux 系统 CJK 字体回退链（`axes.unicode_minus=False`），无豆腐块乱码。
  - 复用 `chart_spec.py` 的 `parse_chart_spec` / `resolve_chart_view` 单一真相源，支持 `line`、`bar`、`dual_axis`、`area`、`scatter`、`views`/`default_view` 多视图、`reference_lines`、`show_data_labels`、`badge` 与 `footnote`，输出带 200 DPI 元数据的 `1200×640` 机构风格 PNG；matplotlib 意外异常时记录结构化警告并回退至 Pillow 渲染器。
- **出版级 `.docx` / `.pdf` 图表嵌入、学术上标与去重参考文献（`app/research_web/fingpt_harness/exporters.py`）**：
  - `_load_chart_spec_file` 接入 `render_chart_spec` 并透传 `footnote`/`source_note`；`_parse_markdown_blocks` 支持拆出段内 `![caption](artifacts/xxx.chart.json)` 与独立链接行并在 Word/PDF 中内联嵌入高清图、图题与脚注；缺失或损坏 `.chart.json` 优雅降级为 `[图表暂不可用：...]`，绝不残留原始 Markdown 语法。
  - `_format_citation_cluster` 与 `_tokenize_inline` 将 `[S1]`、`[S2][S3]`、`[1](#fg-source-1)` 及连续引用簇映射至去重后的 `[1]..[N]` 编号，并在 `.docx` 中渲染为原生上标（`w:vertAlign w:val="superscript"`）、在 `.pdf` 中渲染为 ReportLab `<super>` 上标（如 `1`、`2,3`）。
  - 新增 `humanize_source_title`、`humanize_source_provider`、机器字段转储剥离（如 `字段: asset, name...` / `返回 N 条 DataHub 记录`）及 `_markdown_has_equivalent_bibliography` 末尾书目重复检测，在 `.md`/`.docx`/`.pdf` 末尾按 `[1]..[N]` 呈现清晰人性化的 `参考文献与数据来源` 且不重复追加。
- **离线测试（`tests/test_fingpt_pro_export.py`）**：
  - 覆盖 v2 5 类图表及多视图高 DPI 渲染与 Pillow 回退、`.docx` 图表嵌入（`w:drawing`/`word/media/`）+ 原生上标（`w:vertAlign w:val="superscript"`）+ 人性化去重参考文献、`.pdf` 有效 PDF 嵌入验证、已有书目不重复追加，以及损坏/缺失 `.chart.json` 优雅降级。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在既有 FinGPT 后端导出域（app/research_web/fingpt_harness/）内新增独立纯渲染器 chart_renderer.py 并增强 exporters.py 的图表嵌入、原生上标与参考文献格式化，零新增依赖、路由、进程或跨模块边界变化。","diagrams":[]} -->
