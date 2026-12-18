# 「本机连接」极简弹窗、原生目录选择与天软 `cjpy` 自动离线安装（v2.6.1）

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将「设置 / 数据源」顶部本机连接条收敛为极简单行 + 居中 GlassModal（含方案 C 独立安装说明视图与向上展开 TightSelect 安装目录选择），完全沿用既有 React 壳层、GlassModal 原语与 UI_STANDARDS 令牌体系，未改变前端模块拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在既有 /api/server/data-bridge/* 族下新增 GET /api/server/data-bridge/cjpy.whl 与 POST /api/server/data-bridge/pick-directory 两个受控端点，并登记于 architecture-map.json 与 API Atlas，沿用既有网关鉴权、CSRF、租户隔离与轮询桥接拓扑。","diagrams":[]} -->

## 宿主平台与验收范围

- **宿主平台**：Mac mini（macOS）
- **任务类型**：功能开发（前端交互重构 + 多用户本地桥接 v2.6.1 增强）
- **本平台验收范围**：macOS 本地 Python/JS 单元测试、`UI_STANDARDS.md` 令牌门禁、架构与文档治理校验、`18088` 实机交互验收、GitHub CI 必需检查及合并后 Mac mini 常驻服务部署。Windows 原生实机验证仍归属 Windows 办公机验收，不以 Mac 本地结果冒充 Windows 原生通过。

## 变更摘要

1. **统一「本机连接」极简 UI 与方案 C 安装说明视图**
   - `LocalBridgeStatusBar.tsx` / `SettingsWorkbench.tsx` / `styles/settings-panel.css`：更名为「本机连接」，顶部收敛为无横线单行条，点击「连接我的电脑 / 管理本机」打开居中 `GlassModal`；标题旁 `ⓘ` 按钮以方案 C 平滑切换至独立「`< 安装说明`」视图（支持 `macOS / Windows` 联动，分步阐明命令行一键安装与离线包双击启动两种安装方式）；「自定义名称与目录（可选）」带双向 `grid-template-rows` 动效与向上 4px 展开的 `TightSelect` 目录选择（Windows 支持自动选择/弹窗选择/`D:\rwb`/自定义路径，macOS 支持默认 `~/.rwb`/弹窗选择/自定义路径，避免 iCloud 同步风险）。
2. **原生文件夹选择（安装期 + 已连接研报目录）**
   - `data_bridge_installer.py` / `AccountHistoryWorkspace.tsx`：新增 `RWB_HOME_PICK=1`，在 `install.ps1`（`FolderBrowserDialog`）与 `install.sh`（`osascript choose folder`）中拉起系统原生文件夹选择器并安全落入 `<所选目录>/rwb`，无桌面环境优雅回退默认目录。
   - `data_bridge.py` / `gateway.py` / `scripts/rwb_data_bridge.py`：新增 `POST /api/server/data-bridge/pick-directory` 与 `bridge.prefs.pick_dir`（要求 `v2.6.1+` 客户端，拒绝符号链接目录），在「本机存储 → 本地研报目录」提供「选择」按钮自动回填完整目录路径。
3. **天软 `cjpy` 自动离线安装（v2.6.1）**
   - 新增鉴权端点 `GET /api/server/data-bridge/cjpy.whl`（`X-RWB-Cjpy-SHA256`、`no-store`、`nosniff`）与 `manifest` 校验字段；`install.sh`、`install.ps1` 与 `rwb update` 均自动校验 SHA-256 后离线安装 `cjpy`（`--no-index --no-deps`），篡改拒绝安装且不阻断主连接。
   - 中文化客户端 Wind / 天软诊断提示文案。

## 验证证据

- `ruff check` / `black --check` / `isort --check-only`：全部通过
- `pytest tests/unit/test_rwb_unified_cli_bridge.py tests/research_web/test_local_data_bridge.py -q`：**39 passed**
- `python scripts/dev_preview.py build-ui`：成功构建 `shell-dist`
- `node scripts/check_ui_tokens.mjs --project .`：**PASS**（0 新增裸 `px` / 裸颜色）
- `RWB_REQUIRE_SHELL_DIST=1 node --test tests/javascript/research_web_settings_*.test.mjs tests/javascript/research_web_shell_components.test.mjs tests/javascript/research_web_multiuser_session.test.mjs tests/javascript/research_web_tokens.test.mjs`：**60/60 passed**
- 架构地图、API Atlas、文档治理与项目约束门禁：随本次提交执行验证。
