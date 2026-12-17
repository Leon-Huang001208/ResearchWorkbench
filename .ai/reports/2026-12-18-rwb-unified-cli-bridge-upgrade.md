# 统一 `rwb` 本地客户端 CLI、单目录收口与安全自更新（v2.6.0）

Product-Progress: not-required — 仅升级本地数据桥客户端 CLI（`rwb` 单目录收口、SHA-256 自更新与本机空间偏好），沿用既有「设置 / 数据源」页与多用户网关主架构，待合并与常驻同步后再统一登记进展快照。

- 任务 ID：`rwb-unified-cli-upgrade-20261218`
- 宿主平台：macOS（Mac mini）
- 任务类型：功能开发（Research Web 本地数据桥客户端与网关配套）

## 结构复核

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"新增 app/research_web/multiuser/data_bridge_installer.py 并在 gateway.py/data_bridge.py 扩展 7 条同域 /api/server/data-bridge/* 接口（均已同步至 architecture-map.json、04-api.md 与 API Atlas），保持既有 PAT/会话鉴权、租户隔离与 Zero-Server-Secret 边界，未新增外部服务、数据库迁移或依赖。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"仅在既有 LocalBridgeStatusBar.tsx、AccountHistoryWorkspace.tsx 与 settings-panel.css 中升级一键安装命令、可选安装目录输入、显式更新按钮与本机空间设置表单（0 新增 bare px/hex），不改变页面路由或主壳层拓扑。"} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","diagrams":[],"reason":"仅在 research_workbench_entrypoint/bootstrap.py 增加 rwb bridge <子命令> 透传至 scripts/rwb_data_bridge.py，不改变 Native/Docker 双运行时切换、三公开 Web 安装入口、依赖锁或固定 DSH 契约。"} -->

## 核心交付

1. **统一 `rwb` CLI 与单目录 `<RWB_HOME>` 收口**：
   - 默认目录 `~/.rwb`（Windows 系统盘 `< 5 GB` 自动推荐 `D:\rwb`），指针 `~/.rwb-home` 拒绝符号链接；自动兼容 `~/.rwb-bridge` 与 `~/.rwb-bridge.env`。
   - 动词子命令：`install` / `update` / `rollback` / `start` / `stop` / `status` / `doctor [--export]` / `diagnose` / `config` / `move` / `login` / `uninstall [--purge]`，全量支持 `--yes`、`--json` 与稳定语义退出码（0/2/3/4/5）。
   - 完整仓库版 `./rwb` 新增 `rwb bridge <子命令>` 透传，独立安装自动避让完整版 `rwb` 并保留 `rwb-bridge` 别名。
2. **安全自更新与生产级进程加固**：
   - `GET /api/server/data-bridge/{manifest,script,install.sh,install.ps1}` 统一鉴权且零 URL 令牌；SHA-256 强校验 + 不可变版本槽位 `releases/vX.Y.Z/` + `--version` 冒烟校验 + 失败自动回滚 + `.deps-fingerprint` 增量补包（清华 → 阿里 → PyPI 回退与 `wheelhouse` 缓存）。
   - 跨平台排他文件锁（`fcntl.flock` / `msvcrt.locking`）、JSON PID 身份核验防复用误杀、10s 优雅停机排空、`RotatingFileHandler` 日志轮转（5 MiB × 2）、`/poll` 协议版本握手头（`X-RWB-Bridge-Latest-Version` / `X-RWB-Bridge-Min-Version`）、连续 401 自动停机、可选 `truststore` / `RWB_CA_BUNDLE`、Tailscale/LAN 代理自动绕过及 Windows `schtasks`（降级 VBS）开机自启。
3. **前端可视化升级与本机空间设置**：
   - `LocalBridgeStatusBar.tsx` / `AccountHistoryWorkspace.tsx` 升级极简一键安装命令、可选自定义安装目录、显式单台/批量更新按钮、设备安装盘余量展示及零服务端落盘的本机缓存/研报目录设置面板。
