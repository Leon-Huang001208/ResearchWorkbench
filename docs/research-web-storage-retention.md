# RWB 测试与任务证据留存

目标是让可再生文件尽快退出磁盘，同时保留足以证明交付、恢复和失败原因的最小证据。目录大小只是逻辑占用；每次回收另记录 `df` 的物理空间变化，不能把 `du` 直接写成释放量。

| 类别 | 处理时点 | 保留内容 |
| --- | --- | --- |
| 成功 pytest 的 `--basetemp` 与模拟业务数据 | 实际退出码、同批 JUnit/stdout/stderr 及目录身份核验后，立即回收 | 任务、候选 SHA、批次/用例、目录 inode、运行与回收回执；不等 PR 合并 |
| 成功测试的完整 stdout/stderr | 保留必要结果后正常清理已无用途的本任务可再生输出，不默认完整归档 | JUnit、批次运行/回收回执、最终报告及来源 hash |
| 重复下载物和中间截图 | 先只读盘点和确认用途，再按精确范围处理 | 不能借任意测试 PASS 自动删除；必要视觉/来源证据保留 |
| 已结束的失败、取消或容量终止 | 保存简短真实失败记录，确认本任务根身份和无占用后默认清理可再生根 | 实际退出码、结果、JUnit 是否存在及必要日志；owner 已回收但 outcome 为 failed，不伪报 PASS |
| 执行、根身份或占用未知 | 查明前不删除 | 当前现场和必要记录；业务原件、其他任务资源继续保护 |
| 合并任务的最终证据 | 保留必要短记录、CI/评审与不可替代原件；确需归档时单任务保留集上限128 MiB | exact SHA/tree、验证计划和回执、独立评审、CI 与平台身份、必要现场证据 |
| Git 恢复点、生产恢复档案和业务数据 | 使用各自的受管保全与恢复校验规则 | 新登记且完成交付的普通 Git 恢复点经原保护检查后可不等 7 天轮转，始终保留最新 2 个验证通过的点；未登记历史逐类审核，生产恢复与业务数据不由本规则清理 |
| Docker 镜像、卷、BuildKit 缓存 | 复用 `rwb-docker` 锁与现有 20 GiB 构建缓存预算 | 当前和上一通过镜像、运行服务、业务卷及租约继续保护；不手删 blob 或 `Docker.raw` |

## 每批测试的临时根

Mac mini Git安全备份通过正式`git_safety.mjs --backup-root`选择
`/Volumes/WorkDisk/Data/RWB/git-safety`，卷身份要求和后续命令见[交付流程](AGENT_WORKFLOW.md#中断备份锁与历史工作树身份)。
原内盘恢复点不因新位置自动迁移或删除。跨盘复制继续核对真实源字节，最终由既有v2存储去重。

每个任务同一时间只运行一批 pytest；批次结束后按真实结果、根身份和占用情况回收，再继续下一批。日常使用 `run`，它亲自启动 pytest 并把实际退出码、冻结的最多20个用例和结果写在根外，不依赖手工填写“通过”。默认exact模式核对当前Git HEAD与干净工作树，并固定子进程cwd；示例中的`TASK`和候选SHA必须替换为本任务真实值。未提交的红绿循环显式加`--mode wip`：回执的`exactCheckout=false`，不能当最终候选测试。命令只用于已有Python的离线测试，不安装包、不启动模型或Docker：

```bash
python scripts/test_artifact_retention.py run \
  --parent /private/var/tmp \
  --receipt logs/TASK/batch-01-lease.json \
  --task-id TASK --candidate 40位候选SHA \
  --batch-id batch-01 \
  --node-id tests/research_web/test_example.py::test_case
```

该批会在 `logs/TASK/` 留下实际生成的 JUnit、stdout/stderr、`batch-01.result.json` 和根回执；未生成 JUnit 就记录缺失。低级 `create/admit/retire` 只供受审执行器或中断恢复，`retire` 使用原工具生成的 `--result`。成功回收继续核对同批 PASS、外部证据 hash、目录身份、无占用及原隔离删除条件；不能用旧 PASS JUnit 代替本批结果。pytest 收集完成后、执行开始前检查展开后的主用例数，上限同为 20，并把实际收集的节点写入同批 stdout。回收时按 JUnit 中的类名和用例名逐项核对节点，并检查原选择范围。pytest 在 JUnit 中合并到主用例的子测试，用同批 stdout 的终端汇总和 XML 跳过明细核对差额。旧批次缺少实际收集记录时，差额只接受终端明确列出的通过子测试。普通失败采用下一节的简短失败记录与清理路径，不要求先获得同批 PASS 或完整目录树 hash。工具在起跑前及运行期间约每秒检查512MiB根、64MiB输出和3GiB空间门；超限时终止并等待自己的 pytest 执行结束，再检查该根占用。`run` 仍返回非零，不自动重跑。

## 失败后保全并继续验证

保留的是简短真实失败记录，不默认保留完整临时根。普通失败或容量终止后，确认自己的执行已结束、
登记根身份匹配且无占用，就清理本任务可再生根；owner 记为已回收且 `outcome=failed`。
实际非零退出码、结果、JUnit 缺失和必要日志保持原事实，不把清理当作测试通过，也不由后续 PASS 覆盖旧失败。
这类清理与错误修正后的继续执行无需逐次确认，不要求整棵根的逐文件 hash 或恢复副本。

超过根预算即停止继续累计，仍复查根身份并等待本批 pytest 终止。已知超限等失败先写入租约，写不出则停止发布结果并保留现场。若原生结果写入报错，执行器在任务锁内将真实 wait 退出码、进程组、租约路径、根 nonce、失败原因和输出摘要写入根外失败租约。若原生结果已落盘（例如目录同步失败），走原 `retire` 并保持失败。

仅当原生结果缺失且有上述失败记录时，在原环境用 `python scripts/test_artifact_retention.py recover-interrupted --parent 原父目录 --receipt 原租约 --task-id 原任务 --candidate 原完整SHA --batch-id 原批次`。该命令要求进程组已消失、输出摘要一致、任务锁可取、目录身份一致且无占用，沿原隔离删除流程执行。stdout、stderr 及已生成的 JUnit 均须有可验证的摘要。只有明确记录 JUnit 缺失且复查仍缺失时才允许省略它。回收后仍返回 1，`outcome=failed`、`batchResult=null`，不生成结果文件。指定保留、旧 active、未取得 wait 或失败记录也写不出时保留现场。进程列表、JUnit 和终端摘要均不能代替 wait。

确需保留复现现场时，运行时显式加 `--keep-failed REASON`，写明保留用途；用途结束后按原身份和无占用条件清理。
身份不明、仍在执行或占用的目录、业务原件及其他任务资源不删除。若多个夹具累计超限，缩小批次或将重夹具逐项运行；
源码修正后绑定新候选，沿同一任务继续，不重开任务、退款或清零历史累计。
512MiB根、64MiB输出、3GiB宿主余量和最多20个用例保持，新增依赖、付费调用、服务和部署仍按各自授权处理。

### 控制器中断且未写出结果

旧版 Web 批次若有独立证据证明控制器因 `retention_io_error` 退出 1，worker 已结束但退出码未知，原批次仍为 active 且超出根预算，原始结果及暂存文件均缺失，才在原工作树根目录使用下列命令。`TASK`、`SHA` 和 `BATCH` 必须匹配原任务、40 位候选和批次。保留原始 `stdout`、`stderr` 和 JUnit，禁止搬移或重建回执。保持当前目录为原工作树根，示例中的工具路径替换为已核验的新工具绝对路径。

```bash
python /absolute/path/to/verified/scripts/test_artifact_retention.py retire-interrupted \
  --parent /private/var/tmp --receipt logs/TASK/SHA/BATCH-lease.json \
  --task-id TASK --candidate SHA --batch-id BATCH
```

Web 批次只接受上述目录布局及 `web-序号-时间戳` 批次。`logs/verification/SHA/business-python.log` 必须有唯一匹配的控制器失败记录，原回执同目录的 `interrupted-序号-summary.txt` 须能核对任务、候选、批次、根、失败情形和冻结用例。还须核对 JUnit、收集记录、任务锁、进程与文件占用、目录身份和 nonce。锁繁忙、进程状态不明、证据变更或已有结果时停止。已有结果继续走普通 `retire`。已取得真实退出码的批次沿用 `recover-interrupted`。隔离过程中再次中断时用原命令续跑。若隔离目录已删除但 `retired` 写入失败，`delete_intent` 续跑会因隔离目录缺失而停止。此时保留失败记录并人工核验，不能凭目录消失判定成功。

Research 的 `research-weknora-偏移-纳秒时间戳` 批次沿用上述命令，另传 `--controller-log` 指向原执行窗口 `.system_generated/tasks/task-编号.log` 的绝对路径，并以 `--controller-sha256` 提供从原控制器执行记录独立核实的 SHA-256。不得重建日志或从事后摘要推断控制器退出。仅在原 `rwb-research-batch-YYYYMMDD` 工作树、干净的原候选与 exact 租约下执行。末批唯一失败行和错误输出、原 `interrupted.json`、原执行器核对过的 141 项正式 WeKnora 节点清单按偏移选取的 18 个用例（末批可不足）、实际收集、JUnit 及超额字节必须吻合。缺少任一证据时保留现场。

知识引用 `rwb-knowledge-backrefs-YYYYMMDD` 的 `exact0` 同样须提供独立控制器日志和摘要。指定原候选及 `--receipt logs/TASK/exact/exact0-lease.json`，在登记的原工作树及原分支执行。允许干净的 HEAD 已推进，原候选须为其祖先。逐项核对原 `commands.json` 唯一命令、日志中的完整异常、原租约及 20 个用例。控制器返回 1 不能证明 worker 退出码。

仅此旧中断入口在首次确认失败时冻结根内清单。移动前、隔离后和删除前复核条目身份、内容、根外租约、控制器日志、独立摘要和三份输出。新增、替换、改写或提前移除均停止，仅从 `delete_intent` 续跑可接受原清单中已有条目被删除。普通失败仍使用简短记录。

根外原 lease 在隔离前保存 `outcome=failed`、`failure.reason=interrupted_missing_result`、`failure.exitCode=null`、控制器退出码 1 及输出摘要。即使 XML 全过，worker 退出码仍未知，不补造结果。命令退出码为 1，输出 `status=retired` 表示已回收，`status=blocked` 表示保留现场，均不能认证测试通过。

### 已核实的控制器取消

仅 `risk-merge-1224` 原候选 `9116e734a77d001cd2501ad40dfb5f291e9fa5ee` 的 `risk-002` 适用。依赖受管 `recover-interrupted` 实现，未集成时保持 `managed_recovery_unavailable`。从登记的干净原树调用已集成的 `retire-interrupted`，指定原任务、原候选、批次、`--parent /private/var/tmp`、`--receipt logs/risk/accept/risk-002-lease.json`，并传原会话 `--controller-log` 绝对路径及其 `--controller-sha256`。当前 HEAD 必须包含原候选。

工具固定核对 task-17031 的原始日志和同会话完整转录中的启动、取消请求、控制器返回与系统通知，逐字节校验原命令清单、退出记录和输出，复核有序收集列表及初始租约。事后摘要无效。锁内检查进程、占用和所有权，要求仅有 `owner.json`，JUnit、原生结果和暂存件均缺失。隔离及删除前重复核验，禁止递归删除。仅在已有删除意图、隔离目标仍在且身份匹配时允许续接。标记仍在须重新核对原始归属，标记已移除时仅接受空目录。隔离目标丢失、原路径重现或出现悬空链接均停止，保留未确认状态。检查不通过保留现场。

根外保留 `outcome=failed`、`failureReason=controller_cancelled`、`junitMissing=true` 和原始证据摘要。控制器与测试退出码均为 `null`，命令返回 1。不得凭取消记录验收，原任务需独立重测。

## 最终日志选择

运行中的夹具可能正常删除已经完成的子目录。容量遍历仅容忍登记根内子路径的
`ENOENT`，扫描前后仍核对根的目录类型、设备与 inode；根缺席、替换、权限或 IO
错误继续拒绝。此兼容不改变 512MiB 根、64MiB 输出和 3GiB 空间门，也不替代
执行结束后的身份与无占用核对。对应独立缺陷复现和负例见本次容量探针任务报告。

普通小修仅保留必要的真实结果、失败短记录及CI/评审身份；无用途的本任务再生产物正常清理，不要求逐文件hash或完整日志归档。确实需要选择性归档时可复用 `evidence-retention.json`，下列格式仅属于该归档入口，不是普通源码工作树退出的前置：

```json
{
  "schemaVersion": 1,
  "keep": ["localReceipt.json", "batch-01.xml", "batch-01-lease.json", "batch-01.result.json", "batch-01.stderr"],
  "discard": [
    {
      "path": "batch-01.stdout",
      "sha256": "该文件的64位SHA-256",
      "proof": "batch-01.xml",
      "proofSha256": "JUnit文件的64位SHA-256",
      "batchReceipt": "batch-01-lease.json",
      "batchReceiptSha256": "退休回执的64位SHA-256"
    }
  ]
}
```

`keep` 中必须包含最终报告、审查、批次/退出码回执及不可替代的失败材料；`discard` 只接受同批退休回执明确列出的 stdout/stderr。最终回执、失败/未知记录、恢复材料、下载副本和截图不能借别批 PASS 自动丢弃。缺清单、漏列文件、证明失败、批次不符或哈希变更，收尾保持 `blocked` 且源文件不删。全部工作树的保留集合计超过 128 MiB 时先去重或单独审查必要性，不靠提高上限继续积累。源目录删除前，归档副本会用保留的相对清单重验批次/退出码/JUnit语义；历史源绝对路径不作为唯一可复核依据。

选择性归档只是 Git 收尾前可复核的暂存。Git 最终认证完成且原恢复、资源和占用保护门均通过后，既有 `resource_lifecycle.mjs` 把本任务已归档的临时验证日志登记为退休事件，保存有界摘要，再删除完整临时目录；`cleanup_pending` 或保护门未通过时保留目录，等待后续受管事件补清。代码内任务报告、Git common 收尾回执、正式报告、业务数据及生产恢复原件不随临时日志退休。

### 原任务重启后的资源登记

`iteration_resources.record_task`是现有资源观察登记，不执行删除。原Git工作树路径与common登记匹配、inode保持时，允许刷新挂载后变化的设备号，并仅同步同inode目录记录中的设备号；inode改变仍按实际替换处理。后续清理保留自身的归属、引用、占用和内容检查，设备号刷新不产生新的删除权限。

历史日志和未归并工作树先做只读清单：核对登记身份、进程/打开文件、Git 状态、外部证据 hash 与恢复引用。已合并任务的重复中间产物可按确认的清单回收；未登记或用途不明的文件保留并登记复核责任，不再把它们自动解释为永久必要证据。例外记录归属、用途、容量和下次复核日期。普通Git源码退出沿 `delivery --cleanup`，已合并、clean且无占用的本任务可重建工作树不等业务上线、不先做完整恢复备份；业务数据与实际恢复原件仍受各自规则保护。早期测试临时根回收不改变PR、CI或部署状态。
