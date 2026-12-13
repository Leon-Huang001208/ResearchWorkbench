---
name: etf-index-valuation-report
description: 对照国金 PPTX S09 六章体系，消费 Option-A 统一仓与 research-wiki 生成 ETF/宽基与行业指数投价报告。
---

# ETF / 指数投价报告（国金 S09）

- **所属研究所分组**：`quant`
- **分类标签**：基金
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## S09 六章标准结构
1. 标的概况与指数定位
2. 历史走势、区间收益与最大回撤（动态复权）
3. 估值分位与股债性价比（ERP）
4. 宏观流动性与 research-wiki Era 锚定
5. 资金面、情绪宽度与拥挤度
6. 配置结论与证伪底线

> 执行入口：`app.research_web.research_skills.report_skills:generate_report_skill('etf-index-valuation-report', target)`。
