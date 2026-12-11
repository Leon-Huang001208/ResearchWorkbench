# 账号页极简本机数据源桥接与跨平台启动包交付报告（2026-12-11）

- **范围**：
  1. **跨平台一键下载启动包与永久默认令牌（`app/research_web/multiuser/data_bridge.py`、`gateway.py`、`mcp_facade/harness.py`、`scripts/rwb_data_bridge.py`）**：
     - 新增 `GET /api/server/data-bridge/client-bundle`（仅限已登录浏览器会话），动态打包 `rwb-local-data-bridge.zip`，内含 `rwb_data_bridge.py`、随仓固定 `wheels/cjpy-0.5.2-py3-none-any.whl`、Windows 双击 `start-windows.bat`、macOS 双击 `start-macos.command` 与 `README.txt`；所有个人令牌与 `CJ_KEY`/`TUSHARE_TOKEN` 仅保存于用户本机 `~/.rwb-bridge.env`。
     - `scripts/rwb_data_bridge.py` 新增本机 `~/.rwb-bridge.env` 只读加载与 `cjpy`（天软）独立模式识别/执行。
     - `POST /api/server/me/mcp-tokens` 与 `HarnessTokenStore.create_token` 在未显式传入 `ttl_days` 时默认签发永久有效令牌（改密或停用账号仍自动失效）。
  2. **账号页极简重设计与外观主题色统一（`AccountHistoryWorkspace.tsx`、`phase3-ops-overlays.css`、`appearance.css`、`UI_STANDARDS.md`）**：
     - `#/account` 收敛为与新版设置页一致的居中单栏极简分组卡片（本机数据源 + 个人令牌），保留标准 `RefreshButton`、去除冗余快捷链接与旧版「已授权应用」卡片，新建令牌收为单行备注输入与一次性复制条（支持复制令牌与 `/mcp/harness` 地址）。
     - 在 `UI_STANDARDS.md` 写入全站外观主题色统一规则，并将 `appearance.css` 的 `.tiny-dot.active` 与账号页在线状态圆点、头像底色及主行动按钮统一跟随当前外观主题色 `--accent` / `--action`。
- **架构影响核查**：复用既有账号页 React 壳层、网关进程与仓库内已有 `cjpy` wheel，未新增进程、数据库、外部依赖或 CSS token 债务。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Added authenticated GET /api/server/data-bridge/client-bundle endpoint in gateway.py, build_client_bundle_zip helper in multiuser/data_bridge.py, and changed CreateMCPToken default ttl_days to None without adding processes, databases, or dependencies.","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"Changed HarnessTokenStore.create_token default ttl_days from 90 to None (permanent until revoked or password reset) without altering token schema, auth boundaries, or MCP routes.","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Redesigned AccountSection in AccountHistoryWorkspace.tsx into a minimal Settings-aligned single-column view with local data bridge download and inline PAT creation, unified active status dot color to --accent in appearance.css, and documented theme accent consistency in UI_STANDARDS.md with zero new token debt.","diagrams":[]} -->
