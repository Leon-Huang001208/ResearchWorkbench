---
name: document-reading
description: 解读上传的 PDF、图片、Markdown、CSV 和 Excel，按页码或工作表定位来源。Use when 用户要求阅读研报、财报、说明书或上传资料。
---

# 资料解读

1. 只读取当前会话 inputs 中用户选定的附件；先列出真实文件名和类型。
2. 用 research_run_script 的 Python 读取资料；PDF 使用 `resources/research_helpers.py` 的 `read_pdf`，返回的 page 从 1 开始。空文本页说明需要 OCR，不编造页码。
3. 分别列出原文观点、数据和你的分析；引用格式 `[文件名，第 N 页]`，表格注明 sheet/列名。
4. 发现冲突或缺失时显式列出，不能用零补缺失。
   如需补充资讯，父 Agent 只在当前 Runtime 已暴露 `get_financial_news` 时直接调用；已配置且可用的公开、账户或付费来源自动执行，不逐次确认。工具未暴露时不调用、不重试。读取返回的 `manifest_json` 和 `inputs/datasets/<dataset_id>/manifest.json`，核对 `dataset_id`、`manifest_sha256`、status、实际期间、行数、missing/limitations；复杂 Claw 任务再分配两个子 Agent 读取同一 CSV/JSON，子 Agent 复用父 Agent 已取得的数据集，不重复取数。现有上传资料不必额外联网，所有计算限定已取得口径。
5. 用户要求文件时运行脚本实际生成到 outputs，检查存在且能够重新打开，再给出文件名。不要把聊天正文当 Word/Excel。
   使用数据集的XLSX含原始解析记录、公式或计算说明、`dataset_id`/`manifest_sha256`；DOCX/HTML引用相同 `dataset_id`、`manifest_sha256` 和日期。inputs/datasets材料不算报告产物；CSV公式文本已转义、JSON保留原值，写Excel仍将不可信内容作为文本。

示例：在 research_run_script 中 `from research_helpers import read_pdf; print(read_pdf('inputs/实际文件.pdf'))`。
运行器已经加入当前会话的只读资源导入路径；不要添加相对 sys.path，也不要依赖读取会话根目录或 getcwd。

报告结构见 `templates/report.md`。共享脚本随新会话复制到 resources，不访问宿主资料。

## 规范数据工具（DataHub）
优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_financial_news`：获取最近 1–100 条财经电报快讯快照（支持可选关键词与 top_k）
- `search_announcements`：分页读取东财公告列表或按公告编号读取正文首页 HTML
- `read_research_report`：按研报编号读取国内研报全文 Markdown 或外资研报长摘要（通过 GJ-Research MCP）。
- `get_earnings_transcript`：用 meeting 和明确的港美股代码尝试获取公开页面摘录，不传关键词和日期。若有知丘授权，可指定 source=zhiqiu 用关键词检索，核对公司和日期后用 report_id 查 meeting_detail。覆盖和全文以实际返回为准。
