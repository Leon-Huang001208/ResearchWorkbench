---
name: etf-flow-monitor
description: 根据已提供的 ETF 份额变化与 NAV 计算估算资金流，并按用户提供的类型、行业和主题分类汇总。
---
# ETF 资金流监控

运行 `scripts/calculate.py <relative-input.json>`。资金流口径固定为 `(本期份额 - 上期份额) × 本期 NAV`，同时透明保留价格字段。

输入必须逐项匹配 `references/input-schema.json` 的 `data_contract`：provider、mapping/version、份额/NAV/价格/资金流单位、交易日期口径及不适用复权标记均须明确；未来日期和未审 provider 均拒绝。
输入文件必须是当前工作目录内的普通相对 JSON 文件，不接受文件或目录符号链接；份额差、资金流和分类汇总均经过有限数检查。全部记录参与汇总，最多内联 128 条；超出时由 `row_delivery` 明确省略计数和规范化数据集引用，sandbox stdout 上限为 64 KiB。
日期严格使用 `YYYY-MM-DD`，币种固定为 CNY；`source_hashes` 存在时必须是对象，key 须为非空、首尾无空白且不含 CR/LF 或 Unicode 行/段分隔符的规范名称，value 须为 SHA-256；显式 null 或非规范 key 会被拒绝，字段缺失时结果降级为 partial 并披露 limitation。
输出 schema 同样严格约束 parameters、最多 32 项的 dataset refs 和 provenance：必填字段不可删除、类型/provider/日期/SHA-256 必须匹配且不允许额外字段。
POSIX loader 从 cwd 目录描述符逐组件 no-follow 打开，Windows 校验打开句柄的最终路径和 reparse 属性。`dataset_refs` 与 `source_hashes` 各最多 32 项，输出文本单项最多 4096 字符；完整 JSON envelope 按 UTF-8 计不得超过 64 KiB，成功 stdout 不附加换行，无法表达时返回小型 `workload_too_large` 和 `reduce_scope`，不依赖 sandbox 截断。catalog 只接受严格 comparison evidence artifact 路径，分别重算当前版本 golden 与 comparison run 实际产物摘要，再以数值 `rtol=1e-6`/`atol=1e-8`、非数值严格一致做 JSON 业务比较；启用或回滚时再次验证 artifact 仍存在且绑定未变。

- 类型、行业、主题三类分类均必须由输入提供；缺失时失败关闭。
- NAV、份额或单位不等价时不得计算，也不得用证券代码猜分类。
- 输出仅供研究，不构成投资建议。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_fund_detail`：获取单只公募基金净值、档案、分红或已披露持仓（eastmoney_fund）
- `get_fund_kline`：获取基金日线或历史净值走势（eastmoney_fund，支持 6 位基金代码）
- `get_fund_quote`：获取基金最新净值快照（eastmoney_fund，支持 6 位基金代码）
- `get_fund_detail`：获取基金基本档案、管理人/托管人与费率结构（eastmoney_fund 或 question 问答）
- `get_global_fund_flows`：免密钥获取美国 ICI 共同基金与 ETF 资金流公开统计
- `query_database_table`：受严格参数校验约束的只读单表/库表结构查询或已配置外部结构化取数
