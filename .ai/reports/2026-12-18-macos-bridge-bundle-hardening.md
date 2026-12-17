# 2026-12-18 macOS 数据桥启动包加固与双端预设凭据无损合并

Product-Progress: not-required — 仅加固数据桥客户端启动包脚本（macOS Python 3.10+ 优先探测与 CLT 空壳防护、双端预设凭据无损合并、Mac 一键命令私有暂存目录与清理），不改变页面视觉布局、公开 HTTP API 或默认数据源边界。

- **背景与目标**：
  - 在排查 Windows `start-windows.bat` 闪退问题后，顺手复查同源 macOS 启动包与一键终端命令，发现 3 处真实隐患：macOS 启动脚本未校验 Python ≥ 3.10 且易命中系统 Python 3.9.6 / Xcode CLT 空壳；重装新版带 `.rwb-bridge.preset.env` 的 ZIP 时不会更新已有 `~/.rwb-bridge.env` 中的新令牌；Mac 一键终端命令将临时 zip 落在共享 `/tmp/rwb-bridge.zip` 且未清理。
- **核心改动**：
  - `scripts/rwb_data_bridge.py`：新增纯标准库 `--merge-preset-env PRESET_FILE ENV_FILE` 入口与 `_merge_preset_env_file()`，拒绝符号链接、仅白名单更新 `RWB_BRIDGE_URL` / `RWB_BRIDGE_TOKEN`、原样保留用户自配字段与注释、POSIX 原子写入并保持 `0o600` 权限、输出不回显令牌明文。
  - `app/research_web/multiuser/data_bridge.py`：为 `start-macos.command` 与 `enable/disable-autostart-macos.command` 补齐 `find_rwb_python()`（优先 Homebrew `/opt/homebrew/bin/python3.12`–`3.10` 与 `/usr/local/bin`，跳过未安装 CLT 时的 `/usr/bin/python3`，强校验 `sys.version_info >= (3, 10)`，缺失时输出中文提示）；显式设置 ZIP `create_system = 3` 保证跨平台打包保留 `+x`/`0600` 权限；双端启动脚本在检测到 `.rwb-bridge.preset.env` 且已有 `.rwb-bridge.env` 时调用 `--merge-preset-env` 无损更新连接凭据。
  - `app/research_web/ui_frontend/src/AccountHistoryWorkspace.tsx`：`buildOneLineInstallCommand('macos', ...)` 改将临时压缩包下载至用户私有目录 `$HOME/.rwb-bridge/bridge.zip`（`chmod 700`）并在解压后立即 `rm -f` 删除，改用 `umask 077 && printf '%s\n'` 参数化写入 `.rwb-bridge.env`。
  - `tests/research_web/test_local_data_bridge.py`：新增 macOS 4 脚本 `bash -n` / `create_system == 3` / `0755` / Homebrew Python 3.10+ 探测 / CLT 防护回归测试，以及 `--merge-preset-env` 无损合并与符号链接拒绝单测。

## 结构复核

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/multiuser/data_bridge.py 与 scripts/rwb_data_bridge.py 中加固客户端启动脚本的 Python 探测与预设环境变量无损合并，未改变多用户网关路由、PAT 鉴权、租户隔离或数据桥协议。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"仅调整 AccountHistoryWorkspace.tsx 中 buildOneLineInstallCommand 的 macOS 终端命令字符串（改为私有目录暂存并清理 zip、参数化 printf 写入），不改变组件结构、路由或视觉样式。"} -->
