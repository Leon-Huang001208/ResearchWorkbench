# Mac mini Tailscale 主机名恢复与 Dev Preview HTTPS 治理报告（2026-12-06）

- **范围**：清除遗留重复后缀 Tailscale 主机名引用并统一恢复为 `mac-mini.tail947973.ts.net`，同时在 `scripts/dev_preview.py` 中增加可选 `--private-origin` / `RWB_DEV_PREVIEW_PRIVATE_ORIGIN` 及两阶段 `DevPreviewMiddleware`，在不修改 `app/research_web/main.py` 严格无端口 `RESEARCH_WEB_PRIVATE_ORIGIN` 契约的前提下支持开发预览 HTTPS 访问。
- **架构影响核查**：`research_workbench_entrypoint/resident/model_provider_upgrade.py` 仅将 `LOCAL_KNOWLEDGE_ORIGIN` 常量同步为 `https://mac-mini.tail947973.ts.net:9443`，未改变 `dual-runtime` 与 `private-multiuser` 的进程拓扑、三锁事务、安装契约或 API 路由结构。

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"Updated LOCAL_KNOWLEDGE_ORIGIN hostname to mac-mini in model_provider_upgrade.py and documented optional Dev Preview private origin without changing dual-runtime topology or install contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Updated LOCAL_KNOWLEDGE_ORIGIN hostname to mac-mini in model_provider_upgrade.py without changing private-multiuser gateway routes, OAuth, or tenant isolation.","diagrams":[]} -->
