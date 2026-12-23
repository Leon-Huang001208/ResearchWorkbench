# 本地交付快检

在 Mac 独立工作树中，完成共享测试环境健康检查并设置 `RWB_TEST_PYTHON` 后，先走下面的快检，再启动耗时的 Router 验收。`BASE` 使用受管基线 SHA，`TASK` 使用当前任务 ID。已知失败从本任务上次失败的 JUnit 选取，直接受影响用例按本次改动选择，两个参数均可重复或省略。纯文档不构建。示例中的重复节点只运行一次。

```bash
node scripts/delivery_preflight.mjs --base "$BASE" --task-id "$TASK" \
  --failed tests/research_web/test_datahub.py::test_datahub_module_exists \
  --affected tests/research_web/test_datahub.py::test_datahub_module_exists
```

- 入口用现有规划器读取完整 Git 差异。已知失败在前，直接受影响节点随后，去重后只交给一次 `test_artifact_retention.py run --mode wip`，沿用同任务锁、最多 20 例、容量门和失败回收。任一步失败立即退出，按原流程带 `--signal validation_failure` 重规划，修复后继续。
- UI、构建入口、Shell 校验或依赖构建的 Web JS 测试有变化时，先校验本工作树源码、锁文件和所有产物。旧构建或缺失时使用 `dev_preview.py build-ui --no-install`，在构建锁内核对依赖缓存，缺失或不匹配时直接失败。其他涉及构建的间接改动显式加 `--shell`。不切换预览服务。设置 `RWB_REQUIRE_SHELL_DIST=1` 执行引用 `shell-dist` 或该环境变量的 `research_web*.test.mjs`，并合入直接改动的 Web JS 测试，每个文件只执行一次。测试后复核构建和候选绑定。
- `logs/delivery-preflight.jsonl` 记录耗时、构建复用、候选和待验范围。无匹配项返回 `not applicable`。仅复用当前工作树通过校验的构建，不复用旧测试结论。正式 L0 到 L4、最终 SHA 专属检查、完整 JS 范围、独评、CI 和平台交接照原计划执行。快检不能签发验收回执。

## 2026-12-23 Mac mini 对照

#586 的 `831ee64` 共 261 个路径。逐路径用 `node scripts/plan_verification.mjs --project . --changed-file <路径>` 重放，26 个 L0、76 个 L1、12 个显式 L4、147 个兜底 L4。整批仍为 L4，16 项本地检查报告墙钟约 1707 秒。另一候选 `4cb182891` 在约 1784 秒后出现 DataHub 失败，之前 API、入站 MCP、服务管理三项累计 1465.447 秒。原任务单例复现约 7 秒。当天截至 18:30（北京时间），主仓 `logs/git-safety.jsonl` 的 `delivery-prepare` 中 5 次 `DELIVERY_RECORD_CHANGED` 合计约 3537 秒，按动作统计，不与嵌套备份相加，也不推断为纯锁等待。重试仍需复核候选及占用，不改变锁或恢复点。

本次以 `c9ce17c59` 为基线，在有改动、未构建的独立工作树运行 `node --test $(git grep -l shell-dist -- 'tests/javascript/research_web*.test.mjs')`，148 项中 56 跳过、零失败。改用 `node scripts/delivery_preflight.mjs --base "$BASE" --shell`，过期产物重建后 9.64 秒、有效构建复用约 2.88 秒均捕获同一条已有的 `data-report-directory-filter` 断言失败，仅 1 项依赖本地 node_modules 的测试跳过。上面的 DataHub 示例实测 8.63 秒，使用基线已有的冒烟用例。不同候选、不同用例只比较发现问题的时机，不能据此推算完整验收提速比例。
