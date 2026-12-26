# 修复 V3-M1 去内置 DSH 后多用户常驻网关（8089）启动与主实例核验兼容

macOS 最小缺陷修复（分支 `fix/resident-v3m1-gateway`，基于 `origin/master` `a5953ccc8c6ac651c00ef3a80c8a81f964b16b9b`）。在向 Mac mini 常驻服务（`8088`/`8089`）上线包含 FinGPT V3-M1..M4 的最新主线时，实测自动回滚捕获到 `server_resident_failed`（`resident_gateway_health_failed`）。

## 根因与修复

- **`app/research_web/multiuser/resident.py`**：V3-M1 移除内置 DSH 后，`research_workbench_entrypoint/resident/deploy.py:_sync_runtime_configs` 不再向 `server/resident.json` 写入内置 DSH `"source"` 路径，但 `resident.py` 仍执行 `Path(config["source"])` 导致启动网关抛出 `KeyError('source')`。现改为兼容缺失/空字符串 `source` 并传入 `None`（与 `RuntimeConfig.source: Path | None` 一致），非字符串仍按 `server_configuration_invalid` 拒绝。
- **`app/research_web/multiuser/resident_binding.py`**：`LegacyBinding.verify()` 仍强查 `manager.status()["services"]["runtime"]` 与 `runtime["owned_runtime"] is True`。现与 `multiuser/runtime.py` 对齐：强制校验 `services["web"]` 就绪运行，仅在存在 `services["runtime"]` 键时校验该键；运行时需 `connected=True` 且 `health_check_passed=True`，并允许 `execution_engine/execution_mode == "external_harness"`（保留对旧非外置运行时 `owned_runtime=True` 的严格拒绝）。
- **`tests/research_web/test_multiuser_resident.py`**：补充两项回归测试覆盖无 `"source"` 的 `resident.run()` 与 V3-M1 单进程 `external_harness` 的 `LegacyBinding.verify()`。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅修复 multiuser/resident.py 与 multiuser/resident_binding.py 在 FinGPT V3-M1 移除内置 DSH 后的配置读取与主实例健康核验兼容性，与已合并的 multiuser/runtime.py 及 resident/deploy.py 保持一致，未改变网关架构、进程拓扑、权限隔离或外部接口。","diagrams":[]} -->
