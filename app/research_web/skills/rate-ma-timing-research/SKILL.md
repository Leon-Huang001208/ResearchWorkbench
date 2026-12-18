---
name: rate-ma-timing-research
description: 对单一资产与利率日频序列执行透明、滞后一日的利率均线研究信号计算。
---
# 利率均线择时研究

运行 `scripts/calculate.py <relative-input.json>`。本能力只处理一条最多 5,000 行的日频资产/利率序列：以给定窗口计算利率移动平均，只有当前利率相对均线的绝对乖离严格超过阈值时，均线下降产生 `rate_falling_above_deviation`，均线上升产生 `rate_rising_above_deviation`；相等或未越阈值不产生新信号。研究暴露使用上一观测的持久信号，避免同日数据前视。

输入必须严格符合 `references/input-schema.json`，并提供资产与利率两条序列各自的 `role`、identity、version 和 tenor。角色分别固定为资产指数与政府债收益率，version 分别固定为 `close_v1` 与 `yield_pct_v1`，期限分别固定为 `spot` 与 `10Y`；identity 必须是非空、受限字符的业务标识。synthetic provider 还必须匹配提交 fixture 的精确 identity；`user_input` 可提供其他真实业务 identity 并在输出中原样回传，但不能交换角色、重复身份或改变版本/期限。Wind/DataHub 只有命中 `references/field-mapping.json` 的精确生产身份白名单时才可等价；当前白名单为空，因此均失败关闭。日期严格递增且末日等于数据截止日；provider、字段、百分比/点位/小数单位、交易日语义和复权口径必须完全匹配。历史少于 `moving_average_window + 1` 返回 `insufficient_history`，身份、版本、期限、未来日期、未知字段、非有限数值或不等价来源均失败关闭。完整输出不超过 64 KiB，成功 stdout 无尾随换行。

结果是研究信号，不是交易、下单或个性化投资指令。样本、触发条件、未触发反例、失效条件和数据截止日均写入结果。失效条件包括利率定义或单位改变、交易日错配、融资成本缺失及利率制度切换。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_economic_series`：获取中国 CPI/GDP/PMI/M2、美国 FRED/SOFR/TGA 或世界银行全球 CPI 序列
- `get_economic_series`：获取标准中美/全球宏观序列、官方外部宏观数据集（source+dataset）或 factor_macro 指标
- `get_bond_market_data`：获取债券行情与估值数据（需已配置债券供应商）
- `get_bond_basicinfo`：获取债券基本档案（需已配置债券供应商）
- `get_index_kline`：获取单个沪深或全球指数（含香港恒生指数 HSI）不复权历史日线。目录代码 .HI/.GI 逐个查询，以实际映射和授权为准
- `get_futures_kline`：获取股指、国债或商品期货日线行情与结算价
