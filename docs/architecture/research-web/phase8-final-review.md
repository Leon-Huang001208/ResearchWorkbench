# 阶段八 · 用最初的问题复审（架构演进结项报告）

- **复审日期**：2026-12-16（2026-12-17 补录 Windows VDI 实测与 `windows-2022` CI 诊断）
- **复审基线**：`master` `29c9c5b53860387893fd0b9043b050d02602871d`（Mac mini 线上常驻槽位 `29c9c5b5-20261216T033337Z`，`status: ready`；Windows 实测基于 `681fafe0507f517cfa52a9389fb7495affe4a295`）
- **宿主与验收边界**：本复审主体基于 macOS 本地与适用 GitHub CI（Ubuntu/macOS）实测证据，并于 2026-12-17 补录 Windows 11 VDI（`WIN11-AI-0085`，`681fafe0`）与 `windows-2022` CI（run `49977329825`）部分实测结果；Windows 现代 CPU 完整复验、Linux 原生与 Docker 产品验收仍待完成／保持 `NOT_RUN`。

## 1. 九大代表性验收场景实测对照

| 场景 | 复审结论 | 证据类型 | 实测命令 / 验收记录 | 剩余边界 |
|---|---|---|---|---|
| 1. 新增或调整因子 | ✅ 通过 | 实际运行 | `tests/unit/test_core_financial_primitives.py` + `core/roe_history.py`、`core/{symbols,performance,units,pit_time}.py` 唯一原语收敛 10 处重复 | 历史 `legacy` 量化模块按棘轮逐步迁移 |
| 2. 更换来源 | ✅ 通过 | 实际运行 | `tests/research_web/test_local_data_bridge.py` 全部通过（设备本地请求、缺列/单位/延迟显式标注、不借用管理员账号） | 真实商用厂商额度与许可须另行授权核验 |
| 3. 财报修订（PIT） | ✅ 通过 | 实际运行 | `tests/unit/test_core_financial_primitives.py`、`tests/unit/test_q16_offline_resilience.py` 及第三批 `2026-12-15-history-replay.md` 验证披露前/初版/更正三态无未来信息泄露 | 存量旧库缺口已在 `docs/research-web-history-replay.md` 标识 |
| 4. 用户隔离 | ✅ 通过 | 实际运行 | `tests/research_web/test_local_data_bridge.py`（双用户同名任务、缓存、撤权与跨账号拒绝全通过） | 生产代理层日志与缓存配置须上线开放前独立复核 |
| 5. 中心或模型断联 | ✅ 通过 | 实际运行 | 新增 `tests/unit/test_q16_offline_resilience.py`（3/3 通过）：DSH 不可达时本机 `/`、release、workspaces、sessions、skills、PIT 指挥舱均 HTTP 200；`service_only` 写入 AI 会话显式返回 `403 embedded_research_disabled`；`core/*` 纯离线执行 | 无 |
| 6. 可选远程计算 | ✅ 通过 | 实际运行 | `tests/research_web/test_local_data_bridge.py` + PR #461 126 轮合成并发对照（拒绝无上传、5xx 提示重复扣费且只发一次 POST） | 线上个人估值试点保持默认关闭，按账号授权开放 |
| 7. 多设备协同 | ✅ 通过（Mac/iOS + Win 独立数据桥离线） | 实际运行 | `test_local_data_bridge.py` / `test_multiuser_accounts.py` / `test_multiuser_gateway.py` 全通过；Windows 11 VDI（`WIN11-AI-0085`，`681fafe0`）实测 `scripts/rwb_data_bridge.py --mode standalone --check` 退出码 0（`numpy_imported=False`，本地缓存读写通过） | Windows 真实付费 Wind/Office 连通性待授权实测 |
| 8. 安装和升级 | 🟡 Mac 通过 / Win 部分实测（CI 暴露 `fcntl` 已修待复验） | 实际运行 / 失败已定位修复 | PR #471 `Clean Web install (macos-15)` 15m46s 与 PR #483 8m53s 通过；Mac mini `./rwb resident deploy` 原子升级至 `29c9c5b5` 通过；`WIN11-AI-0085` 实测 `--pip-index-url` 90 包哈希通过但受限于 `AMD Phenom 9550` 缺 `x86-64-v2`（`numpy==2.5.3` 硬件不兼容）；`windows-2022` CI run `49977329825`（`681fafe0`）确认 90 包+`numpy`/`cjpy` 导入通过并暴露 3 处顶层 `import fcntl`，已修复待新 SHA 复验 | Windows 现代 CPU 真机与修复后 `windows-2022` CI 复验、Linux 原生与 Docker 产品验收仍待完成 |
| 9. 文档日常维护 | ✅ 通过 | 实际运行 | `check_documentation_governance.mjs`（1660 文件 0 违规）、`check_doc_health.py --enforce-ratchet`（`docs/` 下 `current` 140，0 违规）、`context_bootstrap.py --json`（6,787 B）均已接入 CI | 6 份核心文档已设字节上限棘轮，后续迭代继续受控 |

## 2. 改造前后实测对照（无编造百分比）

| 维度 | 改造前基线（`84795d4f` / `1990d8e8`） | 改造后现态（`29c9c5b5`） |
|---|---|---|
| 新会话上下文恢复体积 | 需串读 `AGENTS.md`（18.8 KB）+ `ARCHITECTURE.md`（94.5 KB）+ `DEVELOPMENT_MAP.md`（181.4 KB） | `scripts/context_bootstrap.py --repo-root . --json` 实测 **6,787 B** + `docs/CONTEXT_INDEX.md`（`< 6 KB`） |
| 文档 `current` 分类规模 | `docs/` 下 `current` 膨胀至 280+，无体积上限检查 | `docs/` 下 `current` 收敛至 **140**（全仓 150），核心文档受 `check_doc_health.py --enforce-ratchet` CI 门禁约束 |
| 系统分层与依赖约束 | 无机读分层门禁；存在 `xhs_auditor.py` 跨层反向依赖 | AST+动态导入扫描 646 文件（`check_layer_boundaries.py`），4 条硬禁止 0 违规，3 条历史棘轮封顶并入 CI |
| 4-lane CI 尾延迟 | 103/322（32.0%）模块缺权重，PR #464/#465/#467/#469 最慢分片 **19m31s–19m50s** | 权重覆盖率 **322/322（100%）**，PR #470 实测最慢分片降至 **16m33s** |
| 声明依赖卫生 | `pyproject.toml` 含 3 个零导入废弃包及 `logging` 重复栈 | 移除 `jinja2`/`pgvector`/`python-json-logger`，`zeroImportDeclared == 0`，`logging` 重复栈消除，4 项隐式必需依赖显式建档 |
| 新增维护开销 | 无对应静态门禁 | `Project Constraints` 新增 3 项纯标准库检查，单次 CI 增量实测 `< 3s` |

## 3. 长期契约归属与退出条件

| 契约 / 规则 / 入口 | 长期归属模块 | 自动校验门禁 | 退出或演进条件 |
|---|---|---|---|
| 系统分层边界与棘轮上限 | `docs/architecture/research-web/layer-boundaries.json` | `scripts/check_layer_boundaries.py`（CI 必需） | 3 条历史棘轮计数降为 `0` 后转为硬禁止并移除白名单 |
| 三层边界（确定性 / AI / Agent） | `docs/architecture/research-web/three-layer-boundaries.md` | `tests/unit/test_three_layer_boundaries.py` | 随新 L1 确定性模块增量扩充扫描清单 |
| DSH 运行时协议解耦 | `app/research_web/runtime_protocol.py` | `tests/unit/test_runtime_protocol.py` | 仅当未来引入替代外部执行器并完成全量回归时评估 DSH 退役 |
| 文档分类与核心文档体积上限 | `docs/documentation-governance.json` | `check_documentation_governance.mjs` + `check_doc_health.py --enforce-ratchet`（CI 必需） | 历史计划/手册继续按目录归档；核心文档超限前必须拆分 |
| 依赖卫生与隐式必需清单 | `scripts/check_dependency_hygiene.py` | `tests/unit/test_dependency_hygiene.py` + CI | `legacy` 重依赖迁出 `pyproject.toml` 基础依赖后收紧为强门禁 |
| CI 选路与分片权重 | `scripts/ci_scope.py` + `scripts/ci_pytest_weights.json` | `tests/unit/test_ci_cost_optimization.py` | 每季度或新增 20+ 测试模块时用 `update_ci_pytest_weights.py` 校准 |
| 离线/断联本地可用性 | `tests/unit/test_q16_offline_resilience.py` | `Research Web Checks` | 新增本地确定性核心页面时同步纳入断联只读断言 |

## 4. 原始 20 问最终完成度（截至 Q19 多设备协同补齐）

- **已完成（19 / 20）**：第 **01–16、18、19、20** 问（Mac/iOS 侧已 100% 收口；第 19 问已支持同用户多节点并发、角色与按能力路由、访问终端明细与单台撤销，以及桌面/iPhone 响应式多设备视图）。
- **待异平台真机补齐（1 / 20）**：
  - **第 17 问（跨平台安装复用）**：macOS 干净安装与 Mac mini 常驻上线均已通过；Windows 已取得公司 VDI 实测（`rwb_data_bridge.py` 独立模式零 `numpy` 通过，完整 Web 栈受 `AMD Phenom 9550` 缺 `x86-64-v2` 限制）及 `windows-2022` CI `49977329825` 实测（暴露并已修复 3 处顶层 `import fcntl`），待对修复后新 SHA 复跑 `windows-2022` CI 及现代 CPU Windows/Linux 真机补齐验收。
