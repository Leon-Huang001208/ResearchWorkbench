# Track B 任务书：RWB 能力中心接线、7 维共振联动与线上真机验收（M2）

> **隶属总控**：[V2 多窗口并行总控调度书](./2026-12-13-v2-master-orchestration-index.md) · [V2 完整蓝图](./2026-12-13-a-share-pit-research-v2-continuation-plan.md)  
> **并行波次**：Wave 2 启动（待 `Track A-P1 / M1` 合入 `master` 后切 worktree，避免治理文件冲突）  
> **专属文件边界**：`app/research_web/capabilities/`、`app/research_web/asset_routes.py`、`app/research_web/ui/asset-f9-view.mjs`、`app/research_web/ui_frontend/src/StockResonancePanel.tsx`、`app/research_web/skills/empirical-institute/`

---

## 一、核心目标
把 V1 已经交付在磁盘里的 17 项实证 Skill 正式注册进 RWB 能力中心 UI 与多 Agent Specialist 编排，让 F9「七维共振 + PIT 实证」真正由底层数据湖自动供数联动，并完成真实浏览器与真实外部 PAT 的端到端验收。

---

## 二、原子工作包

1. **`V2-2.1` 17 项 `empirical-institute` Skill 正式接入能力中心 UI**
   - 将 `app/research_web/skills/empirical-institute/` 的 17 项实证 Skill 登记进 [app/research_web/capabilities/institute.py](../../app/research_web/capabilities/institute.py)（`SKILL_INSTITUTE_MAP` 按领域映射至既有 13 组：macro / strategy / quant / tech / energy_materials / consumer / common）及 `seeds` / `catalog`。
   - 同步更新 `docs/manual/api-reference.json`、`outputs/research-web-architecture/reference-skills-*.html` 及 `test_institute_taxonomy.py` / `test_capabilities.py` / `test_documentation_center.py` 合同测试，确保 RWB 网页「研究所与能力」直接可见、可搜索、可一键加入研究草稿。
2. **`V2-2.2` Specialist 投委会多 Agent 路由 & F9「7 维共振」数值自动灌入**
   - 在 `chief-orchestrator-three-horizon-verdict` 配置「问题 → 领域路由矩阵」，提问单股/行业时只按需唤醒对应 1 个行业 Agent + 4 个微观 Agent + 宏观/策略/风控，绝不把全库 Skill 塞给单个 AI。
   - 打通 `GET /api/research/assets/pit-insights` 与 [StockResonancePanel.tsx](../../app/research_web/ui_frontend/src/StockResonancePanel.tsx) / [asset-f9-view.mjs](../../app/research_web/ui/asset-f9-view.mjs)，使 7 维共振面板自动读取底层数值仓分值与证据摘录（预留右脑 `research-wiki` Era 逻辑插槽），遵循 `UI_STANDARDS.md` 零新增裸值债。
3. **`V2-2.3` 线上 F9 页面浏览器真机视觉与交互验收**
   - 部署后在真实浏览器打开线上 RWB 资产页，检查浅色/深色主题、1440/1280/窄屏布局、以及 5 类代表标的（主板 600519.SH / 双创 300308.SZ / 北交 `920xxx` / ST 股 / 缺数优雅降级态），留存截图验收记录。
4. **`V2-2.4` 线上 `/mcp/harness` 6 项 `rwb_pit_*` 工具真 PAT 端到端联调**
   - 使用用户提供的测试用可吊销只读 PAT，在外部宿主（Codex / Antigravity）实测调用 `https://mac-mini.tail947973.ts.net/mcp/harness` 全部 6 项工具（`rwb_pit_research_overview` / `pattern_probabilities` / `stock_history` / `sector_divergence` / `wisdom_cards` / `allocation_regime`），核验鉴权、限流、只读边界与脱敏返回结构。

---

## 三、验收标准
- `node .agents/project-constraints.mjs`、`node scripts/check_ui_tokens.mjs`、`test_institute_taxonomy.py`、`test_capabilities.py`、`test_documentation_center.py` 及 GitHub Actions（含 `macos-15`）全绿。
- 真机浏览器截图与外部 PAT 联调回执（严格脱敏无密钥）归档至 `.ai/reports/`。
