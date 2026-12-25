# Analytics 滚动 ROE 回放

`trace_roe` 仅接受经调用方授权和选版的同一主体、来源和权限范围内的合并报表。按上海自然日检查报告期，按 UTC 比较披露、系统获知和截止时间。保留每一项原始金额、单位、修订号和两个时点。调用方必须重新检查回放权限。

沿用 `core.roe_history.ROE_TTM_DEFINITION` 和 `calculate_roe`。归母净利润过去四季之和除以期初和期末归母权益的简单平均，输出带符号的比率，不做额外年化。年度使用当年累计利润，其他季度使用五个累计利润观测，另需相隔一年的两期权益。仅支持 CNY 和共享单位表的金额单位。零均值、负权益、缺季等沿用原计算规则。固定十进制 28 位有效数字与半偶舍入，最终返回原计算的浮点结果。

输入按期间和指标排序，记录公式标识、输入摘要及适配器、共享公式、单位代码的实现摘要。回放只比较当前实现和冻结记录。无旧实现加载、持久化、真实财报查询、重大重组识别或交易准入。披露及供应商加权平均 ROE 不能替换此定义。

## 同批架构复核

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"项目成员与文件引用链使用既有会话权限检查，工作流仍由原服务执行准入。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"自动任务沿用现有能力准入方法，补查绑定技能的当前状态，不增加调度入口。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"委托转发前和技能结果编码前共用账号策略及个人令牌复核，沿用个人连接与租户后端。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"滚动 ROE 在现有 Analytics 层复用共享公式，仅接收已选版输入，无新存储或网络通道。","diagrams":[]} -->
