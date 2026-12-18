# 2026-12-18 Local Bridge UI Alignment & Reverse-Proxy `RWB_URL` Fix

- Replace native `<Select>` in `LocalBridgeStatusBar.tsx` with standard `TightSelect` (`.rwb-sp-dropdown`) per `UI_STANDARDS.md` Module 7 and unify `.rwb-sp-bridge-drawer-row` / `.rwb-sp-bridge-prefs-fields` controls to `32px` (`var(--space-8)`) Plan A soft-well alignment with zero added bare `px`/`#hex`.
- Auto-expand the 「接入」 drawer with clear upgrade guidance when a pre-v2.6.0 bridge returns `bridge_upgrade_required` on self-update.
- Pass explicit `RWB_URL` in one-line install commands (`AccountHistoryWorkspace.tsx`) and validate/honor `RWB_URL` in `install.sh` & `install.ps1` (plus safe PowerShell 5.1 `pip` mirror fallback and `RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS` allowlist in `gateway.py`) so users behind reverse proxies (e.g. `https://www.huaanifd.com/rwb`) install cleanly without hitting internal Tailscale hostnames.

Product-Progress: not-required — 聚焦数据桥顶栏控件对齐 `UI_STANDARDS.md` 与反向代理入口 `RWB_URL` 兼容修复，不改变产品里程碑与安装契约。

<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"仅将 LocalBridgeStatusBar.tsx 的两处下拉切换为现有标准组件 TightSelect，并调整 settings-panel.css 接入行对齐与 AccountHistoryWorkspace.tsx 一行安装命令中的 RWB_URL 参数，未改变页面路由、壳层架构或组件公共 API。"} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"仅在 data_bridge_installer.py 的安装脚本中增加合法性校验后的 RWB_URL 覆盖与 PowerShell 5.1 镜像回退容错，并在 gateway.py 的 _request_trusted_public_base 增加显式白名单环境变量 RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS，未新增路由或改变安全隔离边界。"} -->
