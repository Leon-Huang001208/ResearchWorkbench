# 开发产物事件驱动清理

## 冲突诊断与 prepared amend（2026-11-06）

`mergeFailure` 是受管 prepare 失败后留下的历史诊断，不是交付接受、CI成功或资源退休凭据。prepared amend 对六字段有界诊断的兼容只恢复原正式读取路径；已解析记录原样保留，不在识别阶段改状态、删失败证据、释放保护或修改共用运行时与备份。

记录只接受 `merge_conflict`、1–255非零整数退出码、空 signal／errorCode、0–4 MiB整数 stderr字节数及小写64位十六进制字符串哈希；零字节与空字节SHA-256必须双向对应。其他形态及额外字段拒绝。该摘要不代替原恢复备份或必要原件，不能从诊断可读推定远端未发布、对象已归并、目录空闲或可清理。原恢复验证、最新基线、分支保护、CI、归属和占用门继续分别执行；本轮前置修复不代表WeKnora任务或资源收尾已经完成。

本项目通过 `scripts/resource_lifecycle.mjs` 接入已验证的共用leon-engineering运行时。
没有定时任务，不更新业务服务，不把合并验收当成生产部署。

## 阶段与保护

新建独立任务按[单工作树 PR](../AGENTS.md#单工作树-pr)由创建方回收。受管任务已合并、可重建且无用途的源码工作树通过 `delivery --cleanup` 正常退出；回执 `cleanupScope=source` 只说明源码与分支已退休，不等部署、不默认完整备份或恢复重演，也不触发业务资源清理。原归属、合并、clean、ignored文件及无占用检查继续执行。实际由resident引用的源码仍走独立的 [Native 上线验收入口](AGENT_WORKFLOW.md#上线验收后的旧工作树退出)，业务原件、未归并工作、其他任务及真实恢复需要材料继续保护。

资源登记只使用 Python 标准库。macOS 上若项目 `.venv/bin/python` 指向虚拟环境外的解释器，登记直接调用同一个解释器的实际路径，避免 Python 在模块启动前等待 iCloud 下载 `pyvenv.cfg`。这条路径禁用 site 初始化，只有资源模块返回成功的登记结果才放行交付启动。

`iteration_resources.record_task` 是资源观察登记，不执行删除。原 Git 工作树路径与 common 登记匹配、inode 保持时，允许刷新挂载后变化的设备号，并仅同步同 inode 目录记录中的设备号；inode 改变仍按实际替换处理。后续清理保留自身的归属、引用、占用和内容检查，设备号刷新不产生新的删除权限。

资源子进程失败时，Git 安全日志及 CLI 错误回执记录阶段、失败类别、退出码或信号、启动错误码、输出字节数和 stderr 的 SHA-256。子进程原始输出留在进程边界内。清理及重新验证沿用各自原有的解释器选择。

以下完整资源归档与恢复流程仅用于实际需要这类恢复证明的任务，不是普通源码退出的默认前置。其入口先完成审查、CI、远端包含、目录归属、占用及所需恢复验证，
并完成Docker/依赖收尾。`iteration_resources` 先按已核验选择清单丢弃获准的成功测试输出，
再以完整 SHA 校验归档必要保留集。Git最终认证完成后，生命周期桥把这一证据根显式标记为
`protection: rwb-required-verification-recovery-originals`。最终、失败、恢复证明等必要原件
继续保存在原归档路径；交付接受事件和缓存报告照常完成，保护本身不算清理欠账。
不得把摘要或原件 hash 当成原件备份。业务数据、凭据、正式报告和未知文件不纳入可删除资源。
源码交付不发部署成功事件；实际部署工具必须在其健康验收通过后提交独立的部署事件。

旧登记未带保护、所有者不符或仍处于隔离回收状态时，桥在任何接受事件前拒绝，保留原件与
原账本。事件会扫描整个 store，因此该保护前置门同时覆盖账本中可由固定路径
`leon-engineering/resource-closeout/<task>/evidence` 明确认定的其他 RWB 任务及项目归档，
不能因本任务已保护而顺带删除另一任务原件。只检查 live resources，不把已退休摘要当作待删除原件。
当前共用 API 不支持保护升级，也不允许已接受任务重新登记，因此不能伪报已升级。
已有正确保护的 active/accepted 登记须通过项目只读指纹复核，才幂等继续；归档缺失不重建。
该指纹以真实内核身份 schema 交叉测试；符号链接、内容/身份漂移均拒绝。其他未保护资源的
真实占用、预算与身份门仍由原内核执行，不以伪造 active owner 或 busy 状态保护必要原件。

`git-finalization.json` 为 `complete` 时沿用原证明认证门；受管恢复保留原 `pending` 时，
桥调用项目 `validateCloseoutRecovery`，复用完整恢复证书校验，核对原证明、epoch、
实际 delivery、独评、v2 备份 manifest 与资源重新验证链，再检查本任务路径及分支仍缺席、
其余保留引用及工作树仍满足原保全审计。缺失、漂移或不匹配证据均在创建生命周期引擎前拒绝，
不改原证明，不递归调用交付入口，也不重放 Git、资源删除或实际恢复。
校验器使用静态 ESM live binding；桥模块求值时不调用它。不得在 CLI 的顶层
`await runDelivery()` 内动态导入尚未完成求值的 `git_safety.mjs` 自身，否则会形成等待环。
CLI 子进程与普通模块调用分别留证；模块导入测试不能替代真实入口验证。

共享运行时须由受管安装器安装并校验，manifest必须包含资源内核。缺失或漂移返回
`cleanup_pending`，不伪报cleaned。该状态保留Git成功信息，后续status/cleanup事件可补清。
全局安装、宿主重载及实际启用需要对应授权；源码存在不等于已启用。

`.agents/resource-lifecycle.json`启用项目接入。共用内核负责每项目100条/10MiB摘要上限、
部署目标当前/上一版本、共享引用和macOS占用检查。RWB向宿主预算报告既有BuildKit收尾
观测量及回执哈希，与已登记文件缓存合计20GiB；它仍用原BuildKit操作锁和LRU回收，
不删除底层snapshot/blob。观测来自最近一次工具回执，未刷新不能当成实时空间证明。
总量超限则记欠账，不停止使用中的资源来达标。

## 单一缓存 adapter 的私有委托报告

默认不存在 `Git common/leon-engineering/cache-report-delegation.json`，报告行为及返回结构保持原样。
跨 checkout 只能由已获明确用户授权的本机操作者在源码交付后建立该私有配置；不从 HTTP、库参数
或业务配置接收 grant。文件里的授权来源/日期是审计元数据，不能自行证明用户已许可。
固定 schema 如下，各层未知字段拒绝，最多 32 个不重复任务：

| 字段 | 固定含义 |
| --- | --- |
| `schemaVersion` / `adapter` | `1` / `rwb-buildkit` |
| `authorization` | `source: explicit-user`、真实日历日期 `date: YYYY-MM-DD`、`scope: report-frozen-cache-observation` |
| `owner` / `reporter` | 各自含 `projectRoot: {path,dev,ino}`、`commonDirectory: {path,dev,ino}` 及 `originSha256`；dev/ino 为十进制字符串 |
| `tasks` | 每项只含 `taskId`、冻结资源回执原字节的 `receiptSha256`、`afterBytes` |

配置须为当前用户拥有、0600、单硬链接、无别名的普通文件，上限 64 KiB；FD 有界读取并检查前后身份。
委托绑定时的资源回执也按私有 FD 快照读取（上限 16 MiB）。两侧真实 root/common 的路径与 dev/ino 均须匹配；
固定系统 Git 只读复核仓库及 origin，清除继承的 `GIT_*` 覆盖，禁用系统/全局 Git 配置与惰性 fetch/replace。
`originSha256` 为该边界下 `remote get-url origin` 去首尾空白结果的 SHA-256，两侧 digest 必须相同；不输出 URL。

当前任务须匹配冻结回执 SHA 与字节数；builders 必须恰为 `desktop-linux`、`rwb-dev-builder`，
各分项 bytes 为安全非负整数、安全求和后等于 afterBytes。原 owner 须已 enrolled，单一 adapter 仍属于它；
当前 ledger 的 bytes/SHA 须属于 grant 的获准冻结观察链，且 bytes 等于本任务值。桥不执行任意旧值的首次替换，
首次更新须由获授权操作者单独完成。配置、回执、双侧身份/origin、当前 owner 与观察链在报告前再核对；复核时发现漂移即拒绝，不发事件。

只有 `reportCache.project` 使用 owner；enroll/register/交付事件继续归 reporter，不迁移 owner 或新增 adapter。
委托返回 `cacheReport`，仅含 owner/reporter、回执/配置 SHA、字节数及冻结观察标记；previousBytes/sequence 仅作审计。
该委托上报路径不测量 Docker、不调用 builder maintenance/GC、不改服务，复用已获准的冻结观测，不声称实时或最新。
其他既有 Git、资源、预算和缓存安全门保持。原 API 仍是 last-observation 写入，只会原子拒绝跨 owner 变化；
没有 CAS，不能保证阻止最后复核到写入之间的同 owner 并发观测变化或覆盖，不能把审计快照写成 CAS。

## 交付锁与未发布修订

`node scripts/git_safety.mjs lock-status --project "$PWD"` 只读显示 `holder`（当前持锁任务、PID、阶段和耗时）、`waiting`（等待顺序）和有活动时的 `detached`（锁外工作）。旧入口的锁可能只有 PID。进度文件不授予写权限，异常退出或超时的等待者不会阻塞后续请求。仓库独占锁仍是唯一的准入依据，禁止手删锁或改登记。

`delivery` 默认遇忙立即返回 `REPOSITORY_LOCKED`。可追加 `--wait-ms 120000`，按每次申请仓库锁的等待上限排队，到期返回 `REPOSITORY_LOCK_TIMEOUT`。等待只发生在进入临界区之前。备份库占用仍立即返回 `BACKUP_STORE_LOCKED`。重试前核对当前交付状态，保持原任务、参数和备份根。

仅未发布的 `--prepare --amend-prepared` 使用分段锁。先在仓库锁外完成完整 fsck，持锁冻结候选、历史和两棵树，再释放任务锁与仓库锁。备份与历史恢复在独立备份锁内运行，释放后重新申请仓库锁。回锁后再次完整 fsck，重验分支、引用、工作树、占用、源内容、备份载荷、日志、清单、封印、远端和回执身份，再原子替换登记。重放同样验证历史恢复。锁外中断或重新入锁失败时不采纳结果，旧回执保留，已封存且匹配的点可在重试时重新验证。发布、合并、退休权限保持原状。

新建 v2 恢复点时，仅在同仓已封存的恢复点中查找内容相同的跟踪文件。重新核对源文件描述符、内容和私有池对象后直接引用，模式按各自文件记录恢复。`backup-v2` 的 `matched`、`bytes` 为复用文件数和字节数，`written`、`writtenBytes` 为实际暂存的跟踪文件数和字节数。混合草稿没有 v1 证书，只能由本次创建者在真实恢复后转换。纯池恢复成功才封存 v2，整点命中也要重新恢复。修订采用本次实际恢复的清单摘要，失配即拒绝。

同一恢复点的逐文件日志共用 Git 版本与 HEAD，封印前再核对，逐条持久化不变。v2 恢复从私有池直接读取已核对的跟踪文件，权限调整只作用于恢复区。`delivery-prepared-amend-recheck` 记录回锁后的载荷校验毫秒数 `payloadMs`、源复核毫秒数 `sourceMs` 和恢复点数量 `points`。

## 备份退出

新任务成功清理时登记其恢复点ID和认证manifest哈希。后续交付/恢复事件使用原正式
backup-prune入口：满足原全部保护条件且不是最新两份有效点时可立即退休，无7天等待。
已登记点的哈希变化、对象缺失、未归并或未提交成果、活动和独有锚点仍拒绝。
共享payload只在没有任何保留点引用时回收；不对活动Git对象库做gc/repack/prune。

公开backup-prune同样默认保留未登记旧点并报告`legacy_policy_review_required`。
历史存量先出清单、逐类批准，不因目录名、年龄或已停止推断可删。
对象修复隔离备份继续受保护，必须单独确认；不会自动迁移或删除。

清理自身不制造永久全量备份；恢复点沿原去重存储复用。私有完整明细留在
Git common dir的`leon-engineering/resource-closeout/<task>/lifecycle.json`，普通CLI仅返回计数和引用。
状态变化才通知，欠账不等于交付失败，也不等于已经清理完成。

## 验收

本机执行原Git安全、prepared修订、原迭代收尾与新增生命周期桥合同。
Project Constraints沿同一Git safety步骤增加桥合同，不新增job、runner或依赖。
真实临时 Git/v2 备份及正式恢复生成的证书桥回归位于 `tests/javascript/git_safety.test.mjs`；
覆盖 partial cleanup 与历史退休证书、坏/缺/错候选/过期摘要、delivery/资源/备份漂移、
保留引用缺失或倒退及任务路径重现。原 `complete` 桥与保护登记单元回归在 `resource_lifecycle.test.mjs`。
安装了已验证共用运行时的宿主另执行 `node --test tests/javascript/fixtures/resource_lifecycle_kernel_contract.mjs`：
使用全新临时 store 的真实内核，证明原件字节/hash保留、无隔离/删除、接受事件与缓存报告完成，
并覆盖旧未保护登记、隔离中断、身份/符号链接/缺失归档与其他占用资源。该显式宿主合同不增加
通用仓库 CI 的外部运行时依赖；未执行时不能声明真实内核集成已验证。
共用框架独立覆盖三次迭代、部署轮转、引用、预算、摘要读取、SIGKILL恢复和真实macOS占用。
没有Windows/Linux本机证据时保持NOT_RUN；未更新常驻服务或执行生产部署。
