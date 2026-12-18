# 2026-12-18 `rwb resident recover` 跨主机重启 APFS `st_dev` 刷新修复

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"在 research_workbench_entrypoint/resident/deploy.py 的 _restore_snapshot_or_reconstruct() 中新增 _refresh_snapshot_binding_devices()，仅在 prev_slot 与 research-web 目录属主、非符号链接、规范路径及 st_ino 严格一致的前提下刷新 macOS APFS 跨重启变动的 st_dev，不改变双运行时拓扑、安全校验门或任何外部依赖。","diagrams":[]} -->

## 背景与问题
在 macOS APFS 环境下，主机重启后会动态重新分配卷设备号 `st_dev`，而目录的 `st_ino` 与属主保持不变。当常驻部署中断留下 `deploy-journal.json` 且主机随后重启时，执行 `rwb resident recover` 会通过 `_restore_snapshot_or_reconstruct()` 将重启前的 `journal["resident_snapshot"]` 原样写回 `server/resident.json`，其中的 `binding.project_identity` 与 `binding.data_identity` 仍保留过期 `st_dev`，导致随后拉起 8089 多用户网关时在 `LegacyBinding._verify_storage_identity()` 持续抛出 `legacy_instance_unverified`（`resident_gateway_health_failed`），形成跨重启恢复死锁。

## 结构决策（`dual-runtime`）
- **决策**：在 `research_workbench_entrypoint/resident/deploy.py` 新增 `_refresh_snapshot_binding_devices(home, prev_slot, resident_snapshot)`，由 `_restore_snapshot_or_reconstruct()` 在写回 `server/resident.json` 前调用；不修改 `LegacyBinding._verify_storage_identity()` 的严格 `(st_dev, st_ino)` 校验，也不弱化 `owner.json` 或跨开机安全边界。
- **不变量与安全门**：
  - 仅在目标目录（`prev_slot` 与 `home / "research-web"`）经 `lstat()` 确认为当前进程用户所有的真实非符号链接目录、`resolve(strict=True) == absolute()`、原 identity 为 `[positive_int, positive_int]`、且 **`saved_ino == st.st_ino`** 时刷新变动后的 `st_dev`（`project_identity` 还校验 `binding.project` 匹配 `prev_slot` 或 `home/current`）。
  - 任意 `st_ino` 不一致、符号链接或属主异常均保持原快照不刷新，继续由下游 fail-closed 拒绝。
  - 深拷贝输入快照，不原地篡改 `journal["resident_snapshot"]`。
- **边界**：不新增依赖、进程、锁或 CLI 参数；不触碰 Docker、Windows/Linux 运行时或公开 Web 安装入口。

## 验证
- 新增单元测试 `test_restore_snapshot_refreshes_st_dev_across_reboot_only_when_inode_matches` 覆盖三类场景：同 inode 变更 `st_dev` 刷新且不改输入、inode 不一致拒绝刷新、符号链接 `research-web` 拒绝刷新。
- 执行 `ruff` / `black` / `isort`、`pytest tests/research_web/test_resident_deploy.py`、`check_doc_sync.py` 与 `project-constraints.mjs`。
