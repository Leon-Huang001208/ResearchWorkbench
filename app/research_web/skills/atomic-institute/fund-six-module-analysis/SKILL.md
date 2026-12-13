---
name: fund-six-module-analysis
description: 对照国金 PPTX S10 六大模块框架，基于本地 PIT 基金仓/DataHub 与知识图谱输出公募基金深度分析。
---

# 基金 6 模块深度分析（国金 S10）

- **所属研究所分组**：`quant`
- **分类标签**：基金
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## S10 六大模块
1. 基金基本档案、费率与规模容量
2. 业绩收益、夏普与最大回撤
3. 持仓穿透、行业分布与集中度
4. 风格暴露、择时与选股归因
5. 基金经理稳定性与言行一致性
6. 同类对比、组合定位与风险边界

> 执行入口：`app.research_web.research_skills.report_skills:generate_report_skill('fund-six-module-analysis', target)`。
