# Research Web 技能/连接器重塑、跟手侧栏、全站字体统一与设置内嵌插件报告（2026-12-07）

- **范围**：
  1. **技能与连接器极简分栏工作区**：`SkillsWorkspace.tsx` 去掉卡片与左侧栏图标及冗余数字，拆分买方大师为「国内大师（9）/ 国外大师（24）」，合并新建/导入为单分裂按钮并修复中文 IME 输入；连接器基于真实 DataHub 9 域 · 63 工具契约重建（`app/research_web/capabilities/tools.py` 透出 `domain`、`capability`、`business_fields`），并将「添加 MCP」升级为固定高度零闪烁毛玻璃弹窗。
  2. **动效、侧栏与全局排版统一**：`PrimaryRail.tsx` 改用常驻单一浮层容器实现 6 模块 GPU 跟手滑行、高度过渡与方向性淡入；`tokens.css` 与 `appearance.css` 将 `--text-3xs`～`--text-5xl` 绑定 `--glass-font-scale` 并启用统一抗锯齿，移除中文负字距与子模块字体覆写，全站向设置页排版看齐；统一主按钮 `border: 0` 净边与弹窗背景模糊退场动效。
  3. **插件与沙箱收归设置弹窗**：从主导航「能力」菜单移除插件（仅留技能/连接器），在设置中心新增 `#/settings/plugins` 分区直接内嵌 `[data-plugin-workspace]`，升级为设置原生卡片、分段审批范围切换与自定义 ZIP 选择触发器，原 `#/skills?kind=plugin` 路由与测试保持兼容。
- **架构影响核查**：`ui` 与 `capabilities` 的后端权限边界、DataHub 权威契约、插件沙箱审核接口与路由兼容层均未改变，现有架构图无需重画。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Refined Skills/Connectors split studios, persistent gliding dock flyout, unified global typography tokens/antialiasing, live-blurred modal transitions, and embedded Plugins & Sandbox inside SettingsWorkbench (#/settings/plugins) without changing shell architecture or route ownership.","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"Exposed existing DataHub schema metadata fields (domain, capability, business_fields) on tool summaries in app/research_web/capabilities/tools.py without modifying capability lifecycle, schema authority, or execution/approval boundaries.","diagrams":[]} -->
