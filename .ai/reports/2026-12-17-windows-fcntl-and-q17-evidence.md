# 2026-12-17 Windows 跨平台 `fcntl` 兼容修复与第 17 问实测证据

Product-Progress: not-required — 修复 Windows 上导入 `app.research_web.main` 时触发的 POSIX `fcntl` 导入异常并补录第 17 问 Windows VDI / `windows-2022` CI 实测证据，无 Web 产品界面或公开 API 变更。

- **背景与实测发现**：
  - 在公司 Windows 11 VDI（`WIN11-AI-0085`，检出 `681fafe0`）隔离到 `D:` 实测：`setup-web.cmd --no-start --pip-index-url https://pypi.tuna.tsinghua.edu.cn/simple` 完成前后端构建与 90 个锁依赖哈希安装，但受 VDI 虚拟 CPU（`AMD Phenom 9550`，缺失 `x86-64-v2` / SSE4.2）硬件限制无法导入 `numpy==2.5.3`；同机实测 `scripts/rwb_data_bridge.py --mode standalone --check`（系统 `py -3.12` 与 `.venv` 均退出码 `0`、`numpy_imported=False`、`LocalQueryCache` 读写命中正常），随后清理 `D:\ResearchWorkbench`、`D:\rwb-home`、`D:\rwb-tmp`（释放 `+1.42 GB`），`C:\Users\user\ResearchWorkbench` 零触碰。
  - 在 GitHub `windows-2022` CI（[run 49977329825](https://github.com/Leon-Huang001208/ResearchWorkbench/actions/runs/49977329825)，`681fafe0`）现代 CPU 环境下，全部 90 个锁依赖与 `numpy`/`cjpy` 安装并导入通过，暴露出 `app/research_web/local_store/workdisk.py`（及同源 `app/research_web/pit_cockpit_routes.py`、`app/research_web/multiuser/runtime.py`）顶层无条件 `import fcntl` 导致 Windows 报 `ModuleNotFoundError`。
- **核心改动**：
  - `app/research_web/local_store/workdisk.py`、`app/research_web/pit_cockpit_routes.py`：改为跨平台条件导入 `fcntl` / `msvcrt`，POSIX 路径保持不变，Windows 路径使用 `msvcrt.locking`（持锁后写入 1 字节种子、区分 `EBADF`、失败关闭不泄漏 fd），同时补齐 `is_symlink()` 与 `getattr(os, "O_NOFOLLOW", 0)` 校验。
  - `app/research_web/multiuser/runtime.py`：改为条件导入 `fcntl`，非 POSIX 平台在 `RuntimePool.__init__` 建目录前显式失败关闭返回 `RuntimeErrorSafe("runtime_platform_unsupported")`。
  - `tests/research_web/test_windows_fcntl_compat.py`：新增隔离进程 `fcntl=None` 导入 `app.research_web.main` 及 3 个锁模块的回归测试，以及 `msvcrt` 加锁、超时、`EBADF`、symlink 拒绝与双缺 fail-closed 覆盖。
  - 同步更新 `docs/research-web-platform-support.md`、`docs/architecture/research-web/phase8-final-review.md`、`docs/architecture/research-web/{03-data-files.md,05-security-validation.md,readme-review.json}` 与 `docs/generated/py_file_index.md`。
- **验证证据**：
  - `pytest tests/research_web/test_windows_fcntl_compat.py tests/research_web/test_local_store_core.py tests/research_web/test_multiuser_runtime.py tests/research_web/test_v3_pit_cockpit_ui.py --confcutdir=tests/research_web -q`：67 passed。
  - `ruff`、`black --check`、`isort --check-only`、`generate_py_file_index.py --check`、`check_layer_boundaries.py`、`check_doc_health.py --enforce-ratchet`、`check_documentation_governance.mjs`、`.agents/project-constraints.mjs`：全部 0 违规。
- **未验证项**：修复后新 SHA 的 `windows-2022` CI 复验将在本 PR 合并到 `master` 后按用户明确授权执行；Linux 原生与 Docker 产品验收仍为 `NOT_RUN`。

## 结构复核

<!-- architecture-review {"group":"research-api","structure":"unchanged","diagrams":[],"reason":"仅将 app/research_web/pit_cockpit_routes.py 的顶层 fcntl 改为跨平台条件导入并补齐 symlink/O_NOFOLLOW 与 msvcrt 失败关闭，未改变 HTTP 路由、鉴权或数据模型。"} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","diagrams":[],"reason":"仅将 app/research_web/local_store/workdisk.py 的顶层 fcntl 改为跨平台条件导入并补齐 msvcrt 锁兼容与 BaseException 释放，WorkDisk APFS UUID 校验、存储目录布局与数据源契约均保持不变。"} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"仅将 app/research_web/multiuser/runtime.py 的顶层 fcntl 改为条件导入并在非 POSIX 环境显式返回 runtime_platform_unsupported，macOS Native 多用户运行时池隔离与安全契约保持不变。"} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","diagrams":[],"reason":"仅向 scripts/select_ci_pytest_shard.py、scripts/ci_pytest_weights.json 与 scripts/ci_scope.py 登记新增的离线回归模块 tests/research_web/test_windows_fcntl_compat.py（322→323），未新增 workflow/job/runner/依赖或放宽检查范围。"} -->
