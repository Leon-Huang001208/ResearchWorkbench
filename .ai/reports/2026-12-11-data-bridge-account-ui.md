# 账号页一键本机数据源桥接卡片与跨平台启动包交付报告（2026-12-11）

- **范围**：
  1. **跨平台一键下载启动包（`app/research_web/multiuser/data_bridge.py`、`gateway.py`、`scripts/rwb_data_bridge.py`）**：
     - 新增 `GET /api/server/data-bridge/client-bundle`（仅限已登录浏览器会话），动态打包 `rwb-local-data-bridge.zip`，内含 `rwb_data_bridge.py`、随仓固定 `wheels/cjpy-0.5.2-py3-none-any.whl`、Windows 双击 `start-windows.bat`、macOS 双击 `start-macos.command` 与 `README.txt`；脚本自动预填当前服务基地址，首次运行在用户本机创建 `--system-site-packages` 虚拟环境保留本机 `WindPy`，自动装入 `cjpy` 并可选安装公开源包，所有个人令牌及 `CJ_KEY`/`TUSHARE_TOKEN` 仅保存于用户本机 `~/.rwb-bridge.env`（不回传服务器）。
     - `scripts/rwb_data_bridge.py` 新增本机 `~/.rwb-bridge.env` 只读加载与 `cjpy`（天软）独立模式识别/执行。
  2. **账号页一键管理卡片（`app/research_web/ui_frontend/src/AccountHistoryWorkspace.tsx`）**：
     - 在 `#/account` 页面复用 `UI_STANDARDS.md` 标准组件（`GlassCard`、`Badge`、`Button`、`StatusBanner`、`RefreshButton`）新增「本机数据源桥接与个人令牌」卡片：实时显示本机桥接在线状态与可用数据源清单、一键下载启动包、一键生成/复制/吊销个人令牌及复制 Claude Code MCP 接入命令，同时修正 `/mcp/applications` 链接以适配反向代理子路径前缀。
- **架构影响核查**：复用既有账号页 React 壳层、网关进程与仓库内已有 `cjpy` wheel，未新增进程、数据库、外部依赖或 CSS token 债务。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Added authenticated GET /api/server/data-bridge/client-bundle endpoint in gateway.py and build_client_bundle_zip helper in multiuser/data_bridge.py without adding processes, databases, or dependencies.","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Added LocalDataBridgeCard inside AccountHistoryWorkspace.tsx using existing standard UI components (GlassCard, Badge, Button, StatusBanner, RefreshButton) with zero new CSS tokens or standalone styles, and applied base-path helper to /mcp/applications.","diagrams":[]} -->
