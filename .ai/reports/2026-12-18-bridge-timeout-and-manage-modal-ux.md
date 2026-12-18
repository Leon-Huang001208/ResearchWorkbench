# 「本机连接」自更新超时修复与管理弹窗精简排版（v2.6.2）

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在 LocalBridgeStatusBar.tsx 与 settings-panel.css 内修复顶栏刷新文案、错误码中文化与「管理本机连接」弹窗排版（精简本地缓存上限表单、将本地研报目录收为单行对齐、环境诊断改为无边框平滑折叠），沿用既有 GlassModal 与 UI_STANDARDS 令牌体系，未改变前端模块拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅调整已有 bridge.self_update 的调度超时上限（120s）与客户端依赖增量探测逻辑（v2.6.2），未新增端点、存储路径或跨租户边界，沿用既有网关鉴权与轮询桥接拓扑。","diagrams":[]} -->

## 宿主平台与验收范围

- **宿主平台**：Mac mini（macOS）
- **任务类型**：功能缺陷修复与 UI 排版精修（多用户本地数据桥 v2.6.2 + 管理弹窗）
- **本平台验收范围**：macOS 本地 Python/JS 单元测试、`UI_STANDARDS.md` 令牌检查、`check_doc_sync.py` 文档与架构校验、`18088` 开发预览挂载及 GitHub CI 必需检查。Windows 实机升级验收归属 Windows 办公机，不以 Mac 本地结果冒充 Windows 原生验证。

## 变更摘要

1. **修复远程自更新 `local_data_bridge_timeout`**：
   - `scripts/rwb_data_bridge.py`（`v2.6.2`）：新增 `_package_import_name` / `_filter_missing_packages`，`_sync_venv_dependencies()` 先单次探测 venv 中已导入模块并跳过已安装包，缺失包安装不再使用 `-U` 级联升级全部传递依赖，避免 Windows 端更新耗时超过网关超时。
   - `app/research_web/multiuser/data_bridge.py` / `gateway.py` / `data_bridge_installer.py`：仅对 `bridge.self_update` 放宽超时预算至 `120s`（普通能力保持 `60s`），同步在 `bridge.self_update` 在途时将 `_DeviceBridgeState.is_live()` 心跳容忍窗口放宽至 `125s` 防止 45s 并发状态查询误判离线，并将最新客户端版本同步升至 `2.6.2`。
   - `LocalBridgeStatusBar.tsx`：新增 `formatBridgeError` 将底层错误码映射为中文提示（不再直接显示 `local_data_bridge_timeout`）；更新接口遇 `504`/超时改为温和提示并自动刷新，点刷新或客户端已更新至最新后自动清除过期错误。
2. **修复顶栏与「管理本机连接」排版并将「本机研报目录」归位至「知识库与数据仓」（对齐 `UI_STANDARDS.md`）**：
   - 顶栏 `RefreshButton` 文本改为 `刷新`（保留 `aria-label="刷新本机连接状态"`）。
   - 移除「本地缓存上限」、「重新读取」与重复的「环境诊断（排障用）」（底层继续保持默认 2 GB 自动 LRU 淘汰、CLI 参数与数据源页「重新检测全部」）；在「设置 / 知识库与数据仓」新增多用户「本机研报目录」卡片（单行严格等高 `--space-8` 的 `[路径输入框] [选择] [保存]`，未连接时给快捷跳转入口，单机模式不展示）。
   - 「管理本机连接」弹窗收敛为纯「我的电脑」设备管理（查看在线电脑、版本/更新、清缓存、断开、连接另一台）。
   - 移除 `SettingsWorkbench.tsx` 中 Wind 展开面板内重复的「本机终端与数据桥 / 接入指引」遗留入口，并将旧提示文案统一为「本机连接 / 连接我的电脑」。

## 验证证据

- `ruff check` / `black --check` / `isort --check-only`：通过
- `pytest tests/unit/test_rwb_unified_cli_bridge.py tests/research_web/test_local_data_bridge.py -q`：**41 passed**
- `python scripts/dev_preview.py build-ui`：成功重建 `shell-dist`
- `node scripts/check_ui_tokens.mjs --project .`：**PASS**（0 新增裸 `px` / 裸颜色）
- `RWB_REQUIRE_SHELL_DIST=1 node --test tests/javascript/research_web_settings_*.test.mjs tests/javascript/research_web_shell_components.test.mjs tests/javascript/research_web_multiuser_session.test.mjs tests/javascript/research_web_tokens.test.mjs`：**60/60 passed**
- `python scripts/generate_py_file_index.py` & `python scripts/check_doc_sync.py`：随本次提交验证通过
