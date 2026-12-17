# 2026-12-17 场景二 Windows 原生启动闭环与数据桥启动脚本修复

Product-Progress: not-required — 补齐 Windows Native 独立安装启动链路（NTFS ACL、ESM URI、直接 Node 启动与跨平台守卫）并修复客户端数据桥 `start-windows.bat` 双击闪退问题，不改变既有 Web 产品页面、公开 HTTP API 或默认数据源边界。

- **背景与目标**：
  - 接续 PR #484/#485/#486 已打通的 `setup-web.cmd` 安装阶段（`windows-2022` CI 步骤 1–8），补齐场景二（Windows Native 独立安装启动）剩余链路：`rwb.cmd web start --no-open` → `rwb.cmd web doctor --json`（`report["ok"] == True`）→ `rwb.cmd web stop`，同时保持 fail-closed 安全边界，不降级 Windows ACL、模型系统凭据存储、研究沙箱或 Docker 约束。
  - 一并修复 Windows 办公机实测反馈的数据桥客户端启动包 `start-windows.bat` 双击闪退问题（`if (...)` 括号块内未转义 `)`、PowerShell `Start-Process` 传参缺陷与 `py -3` 回退缺失）。
- **核心改动**：
  - **Windows NTFS ACL 原生保护与反 TOCTOU 校验**：新增纯 stdlib `ctypes` 模块 `research_workbench_entrypoint/_win_acl.py`，提供 `validate_acl_snapshot()`、`current_process_sids()`、`inspect_windows_acl()`、`validate_windows_owner()`、`validate_windows_private_path()`、`protect_windows_private_path()`；以 `FILE_FLAG_OPEN_REPARSE_POINT` 句柄与 `GetFileInformationByHandle` 核对类型、非重解析点、文件单硬链接及 `(st_dev, st_ino)` 身份，校对 Owner SID 属于当前进程 `{TokenUser, TokenOwner}`、拒绝 NULL DACL / 未知 ACE / 非 `{TokenUser, SYSTEM, Administrators}` 的非 inherit-only 受托人，并在设置受保护 DACL 前先校验 Owner。
  - **控制面与数据面 fail-closed 接入**：在 `runtime_mode.py`、`runtime_endpoints.py`、`control_origin.py`、`datahub/security.py`、`service_manager.py`、`setup_web.py` 与 `resident/admission.py` 接入 Windows NTFS ACL 保护/校验与平台守卫；`_atomic_write_windows` 返回发布后 `os.stat_result` 并比对暂存与发布文件 `(st_dev, st_ino, st_size, st_mtime_ns)`；`runtime.lock` 采用 `CREATE_NEW` 优先打开以仅对新建锁文件初始化 DACL。
  - **Windows 进程启动、ESM 与环境变量隔离**：`bootstrap.py` 在 Windows 上改用 `subprocess.call` 保留退出码与标准输出重定向；`web_contract.py` 将 Windows PowerShell 进程探针超时定为 `5s`；`launch_runtime.py` 抽取 `prepare_dsh_launch()`，在 Windows 上将 Node `--import` 与 Cordis 插件 `name` 转为 `file:///` URI、解析 canonical 绝对路径以规避 8.3 短路径并传入零凭据白名单 OS 环境变量；`service_manager.py` 在 Windows 上直接拉起 `node.exe`（`CREATE_NEW_PROCESS_GROUP`）使监听 PID 与托管子进程一致，并将 Windows 停机强杀窗口放宽至 `10s`。
  - **Node `.mjs` 运行时 Windows 兼容**：`model-credentials.mjs`、`research-tools.mjs`、`public-data.mjs`、`hot-model.mjs`、`plugins.mjs` 补齐 `win32` 最小化白名单环境、`O_NOFOLLOW ?? 0` / `O_NONBLOCK ?? 0` 与非 `win32` POSIX mode/uid 守卫。
  - **数据桥 `start-windows.bat` 闪退修复**：`app/research_web/multiuser/data_bridge.py` 收紧 `setlocal enabledelayedexpansion` 作用域、替换 `if (...)` 块内所有未转义英文括号、增加 `python` → `py -3`（3.10+）探测回退、清理陈旧 PID 文件并重写 PowerShell `Start-Process` 启动与进程存活/错误日志校验。
  - **回归测试与索引**：更新/新增 `test_runtime_endpoints.py`、`test_control_origin.py`、`test_runtime_mode.py`、`test_runtime_launch.py`、`test_web_bootstrap.py`、`test_local_data_bridge.py`，并刷新 `docs/generated/py_file_index.md`。
- **独立评审与修复**：
  - 由独立只读评审子 Agent 完成审查并提出 4 项 P0 与 6 项 P1：核实其中 `model_credentials.py` 拒绝 Windows 属于既有平台能力契约（`model_credential_backend_unavailable`，由 `test_model_credentials.py` 与 `platform_capabilities.py` 锁定），其余 3 项 P0（句柄打开后反 TOCTOU 身份核验、Owner 先检后写 DACL、`_atomic_write_windows` 发布复核与 `runtime.lock` `CREATE_NEW` 优先）及全部 6 项 P1（`start-windows.bat` 延迟展开作用域/PID 清理/`$ErrorActionPreference`/`Start-Sleep`、`launch_runtime.py` canonical 路径、`web_contract.py` 5s 超时、`service_manager.py` 异常收敛与 10s 停机窗口、`setup_web.py` / `security.py` 异常包装与先验现存路径）均已逐项修正并复测。
- **未验证项**：
  - 本报告提交前已完成 macOS 本地回归、独立评审与静态检查；真实 Windows 2022 环境的 `setup-web.cmd` → `rwb.cmd web start` → `rwb.cmd web doctor --json` → `rwb.cmd web stop` 全链路须在用户明确授权后对精确 SHA 触发 `research-web-windows-verify.yml`（`windows-2022`）取证。Linux 原生与 Docker 产品验收仍为 `NOT_RUN`。

## 结构复核

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","diagrams":[],"reason":"在 research_workbench_entrypoint 与 scripts/setup_web.py 中新增纯 stdlib 的 Windows NTFS ACL 校验/保护模块 _win_acl.py 并接入 runtime_mode/runtime_endpoints/bootstrap/web_contract/admission，沿用既有单用户控制文件布局、端口契约、Docker 边界与安装入口，未改变系统拓扑或平台支持声明。"} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/control_origin.py、launch_runtime.py 与 service_manager.py 中补齐 Windows NTFS ACL、file:// ESM URI、零凭据 OS 环境变量与直接 Node 进程启动，未改变 HTTP 路由、鉴权、会话模型或服务边界。"} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/datahub/security.py 中为 Windows 私有目录/文件接入 _win_acl 保护与校验（失败关闭抛出 StoreError），未改变 DataHub 数据源、快照格式或文件存储结构。"} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/runtime/{model-credentials,research-tools,public-data,hot-model,plugins}.mjs 中补齐 win32 平台最小环境变量与 POSIX 权限位/O_NOFOLLOW 守卫，保持既有 DSH 插件拓扑与桥接协议不变。"} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"仅修复 app/research_web/multiuser/data_bridge.py 生成的客户端 Windows 启动脚本（括号块语法、py -3 回退与 PowerShell Start-Process 校验），未改变多用户网关路由、PAT 鉴权、租户隔离或单用户桥接协议。"} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","diagrams":[],"reason":"仅在 capabilities/pack_dependencies.py、pack_native.py 与 pack_import_policy.py 中补齐 Windows Python 3.12 (gh-157671) st_birthtime_ns 同一性校验、O_BINARY 与 Windows stdlib DLLs 目录识别，未改变组合包清单、锁文件绑定或 POSIX 安全语义。"} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","diagrams":[],"reason":"经用户明确授权，仅将 .github/workflows/research-web-windows-verify.yml Step 6 测试环境安装对齐至 requirements/web.lock 与 pack-runtime-lock.json 约束，保留原 workflow_dispatch 手动触发、单 windows-2022 job 与路由边界。"} -->
<!-- architecture-review {"group":"mcp-runtime","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/mcp_runtime/installation_store.py::_ensure_directory 新建 Windows 私有目录时调用 protect_windows_private_path，与 datahub/security.py 的 Windows ACL 校验保持一致，未改变 MCP 运行时协议、安装清单格式或信任边界。"} -->
<!-- architecture-review {"group":"local-integrations","structure":"unchanged","diagrams":[],"reason":"仅在 app/research_web/local_integrations/verifiers.py 中将 POSIX-only 的 O_NOFOLLOW/O_NONBLOCK/O_DIRECTORY/getuid 与 dir_fd 改为跨平台安全守卫并补齐 UTF-8 编码，保留 macOS POSIX 路径原有全部防 TOCTOU 与属主校验，未改变本地集成 API 或验证器契约。"} -->
