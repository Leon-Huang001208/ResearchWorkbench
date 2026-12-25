# Research Workbench Agent Rules

## Start here

- 默认使用中文回答。
- 不采用防御式推进：默认实现→直接检查效果→交付。仅按本次改动和实际问题验证，复用仍有效结果；不默认追加审批、完整失败根、逐文件 hash、全量备份或恢复重演。
- 修改已有文件前，先阅读该文件及其模块文档。
- 修改源代码前，阅读 `docs/ARCHITECTURE.md` 和 `docs/DEVELOPMENT_MAP.md`。
- 修改任何前端 UI（`app/research_web/ui_frontend/` 或 `app/research_web/ui/`）前，必须先阅读 `UI_STANDARDS.md`（尤其是第 1.4 节「常用组件视觉与排版硬标准」），严格遵循全站统一组件尺寸、圆角、边框、对齐、主题色与极简原则。
- **18088 开发预览实时验收（mandatory）**：凡涉及前端 UI、页面交互或需用户先看效果再提交的 Mac mini 开发任务，在独立工作树改完并跑 `python scripts/dev_preview.py build-ui` 后，**必须立刻把 `18088` 开发端切到当前活动工作树**（在工作树内执行 `python scripts/dev_preview.py restart --home /Users/leon/.research-workbench-dev --private-origin https://mac-mini.tail947973.ts.net:18088 --python <共享python> --no-build-ui --json`），确保用户强刷 `18088` 就能实时看到改动并验收，禁止改完停在未挂载工作树而让 `18088` 继续跑旧代码；合入 `master` 清理工作树前，再把 `18088` 切回同步后的主仓库 `/Users/leon/Developer/ResearchWorkbench-main`。
- 用 `docs/AGENT_WORKFLOW.md` 选择本地快环、后台/远程执行通道及所需的 worktree 隔离。
- 查询行情、财务、宏观、公告、新闻和研究资料前，先查 [数据源清单](docs/DATA_SOURCES.md)，按覆盖、口径及当前权限选源。发现新的可用来源或已有来源变化时，按清单维护规则在本次任务中更新入口、覆盖和核验证据。

## Engineering requirements

- 新增或修改代码必须使用项目日志设施，并包含明确的错误处理。
- Python 源码变更按实际影响配套相关测试和必要文档；任务报告与完整性检查仅在本次交付需要时使用，不为普通小修机械新增报告或全仓检查。
- 不得把未执行的命令、测试、浏览器验证或平台验证说成已通过。
- 安装 Python 包前必须先获得用户同意，并说明用途。

## Commands and platforms

- 使用当前操作系统环境中的 Python；绝不复制另一操作系统的绝对解释器路径。
- 适用时运行 `python -m pytest`、`ruff check .`、`black . --check`、`isort . --check-only` 及相关 `mypy` 检查。
- 桌面端改动严格遵守 `docs/desktop_packaging.md`；宣称 Windows 支持前，必须有原生 Windows CI 的构建和健康检查证据。
- 发布桌面端版本前，另须在真实 Windows 环境完成安装级冒烟测试。

## Current Research Web delivery phase (authoritative)

机器阶段权威为 `.agents/research-web-stage.json`，依据用户 2026-10-07 明确授权：阶段二、三及 Windows/Linux 平台交接已重新开启。当前 Mac 任务执行功能开发、macOS Native 与 Mac Docker Desktop 验收；Windows/Linux 原生适配、真机及同平台 CI 由对应设备执行，缺设备保持 NOT_RUN，不冒充支持或阻断独立完成的 Mac 任务。

`.agents/verification-policy.json` 保留完整目标计划与风险；Windows/Docker 条件门恢复选取。Docker workflow 仍仅由 Linux 真机对 exact SHA 手动 dispatch；Mac 不发送 Windows/Linux 产品 dispatch。Ubuntu Project Constraints/Research Web Checks 保持通用仓库门。平台能力状态与实际验收分别见 `docs/research-web-platform-support.md`。

## Platform ownership and acceptance (mandatory)

- 24GB Mac mini（macOS）承担主开发、Docker 构建/测试与常驻服务；MacBook Pro 是受控远程操作与浏览器入口，不再承担主要开发计算。Mac mini 负责 macOS/Docker Desktop 真机及适用 GitHub macOS CI，不承担 Windows/Linux 原生验收。
- Windows 真机只负责既有功能的 Windows 适配、Windows 真机验收及远端 GitHub Windows CI 验收，不承担功能开发。
- Linux 真机只负责既有功能的 Linux 适配、Linux 真机验收及远端 GitHub Linux CI 验收，不承担功能开发。
- 每次任务先声明宿主平台、任务类型（功能开发或平台适配）及本平台验收范围。Windows/Linux 适配中发现功能缺陷时，记录复现与证据并交回 Mac 开发任务，不在适配任务中扩展功能。
- 当前宿主任务只以本平台本地验收和适用的同平台 GitHub CI 为完成条件。其他平台的适配、真机及 CI 验收必须交接给对应真机，不得作为当前宿主任务的完成前置条件。
- 总体验收计划和跨平台发布就绪状态仍保留所有目标平台证据；任务完成不等于跨平台已验证。按 `docs/AGENT_WORKFLOW.md` 分开记录本平台任务状态与总体验收状态，不得删门、伪造 PASS 或把未验证平台标为支持。
- CI runner决定原生证据归属：Ubuntu不冒充macOS原生证据；本任务仍保留Project Constraints/Research Web Checks通用仓库门，不表示交付Linux产品。其他平台产品执行由对应设备任务接手。

## Web installation contract (mandatory)

- 每次产品迭代都必须保持公开入口 `./setup-web.sh`、`setup-web.cmd` 与
  `python scripts/setup_web.py` 可从干净 checkout 完成安装；不得依赖开发者全局 Python/Node 包。
- 修改 Web Python/Node 依赖、`app/research_web/`、`app/cli/`、固定 DSH、CJPY、启动器或配置流程时，
  必须同步核对 `requirements/web.in`、`requirements/web.lock`、`scripts/setup_web.py`、
  `docs/research-web-installation.md` 和 `.github/workflows/research-web-bootstrap.yml`；无须改变的文件应由
  安装 CI 证明仍兼容，不能仅凭本机已有环境判断。
- Web 交付必须先完成本机 macOS 相关验证，再等待 GitHub `macos-15` 干净安装、固定 DSH 构建、
  3081/8088 健康检查和 `rwb web doctor --json` 通过；本机成功不能替代 GitHub Mac。安装、共享 runtime、
  Windows launcher、路径/编码/进程和本机集成等平台敏感改动由 Router 标记为需要 GitHub
  `windows-2022`，但 Mac PR/push 不自动触发；必须在 Windows 真机 checkout 待验 commit 后，从该机
  以 exact SHA 执行 `workflow_dispatch`。Windows CI 不能替代 Windows 实机安装、升级、
  Office/Wind 或企业环境验证；未执行的层级必须保留 `NOT_RUN` 或 `MANUAL_REQUIRED`，不得宣称通过。
  Linux 真机任务负责 Linux 适配、实机验收及 GitHub Linux CI；他平台未验证不阻塞 Mac 本平台任务。
  无厂商凭据的 CI 必须把天软显示为“依赖已安装但待配置”，不得伪报可调用。
- 新增用户可配置能力时，Doctor、安装文档、安全清单和一键流程必须同步覆盖；秘密只由本机设置页或
  系统凭据库接收，禁止写入锁文件、安装日志、CI 产物或代码包。

## Safety and delivery

- GitHub 是 Mac、Windows 与 Codex worktree 之间 Git-managed source code 的唯一真相源；不得用云盘、
  Finder/Explorer、U 盘或移动硬盘覆盖同步源码。`master` 是唯一长期集成分支，功能和修复必须从最新
  `master` 建立 `feat/*`、`fix/*`、`refactor/*`、`codex/*`、`platform/windows/*` 或
  `platform/macos/*` 短期分支/worktree，经验证和 PR 合回 `master` 后再清理。
- Windows 默认只 fast-forward 最新 `master` 并做原生验证；只有发现 Windows-only 缺陷时才创建
  `platform/windows/*`。不要长期维护 `windows`、`macos` 或 `develop` 平行分支。2026-10-07 已启用 `master`
  branch protection：必须 PR、最新基线、GitHub Actions 的 `check` 和 `checks`、管理员受约束、禁止强推/删主线、解决讨论。平台条件门仍由任务回执校验，不能宣称全部被 GitHub 无条件强制。
- 不覆盖或回退无关改动。
- 任何 `git push`、PR merge、tag、`gh run rerun`、`workflow_dispatch` 或受管发布前，必须读取 `docs/actions-budget.md` 并核对当前仓库 visibility。private／billable 状态下，当 Actions included usage 达到 95% 或当前 run 返回 billing-blocked 时，仅允许本地编辑、测试和提交；只有当前 Billing/API 证明额度已重置，或 GitHub API 证明仓库已变为 public 且当前标准 runner run 能启动，才恢复远端操作。旧 billing-blocked 记录不能覆盖更新的公开仓库运行证据。
- 并行或高风险的仓库改动必须使用独立 Git worktree；worktree 是本地修改隔离，不等同于后台/远程执行通道。
- 长时但只读的研究、CI 日志分析或审查使用后台/远程；后台/远程任务若编辑仓库且存在并行或风险，必须使用独立 worktree 或等效隔离的远端 workspace。
- 未获用户明确授权，不执行破坏性操作、发布、处理秘密或外部协调。
- 交付时陈述变更、实际执行的命令、证据、未验证项和风险。

### 开发任务持续交付授权（2026-10-14）

- 新旧独立源码任务默认走下方[单工作树 PR](#单工作树-pr)。并行只增加独立工作树，各自就绪即提 PR。Agent 负责任务分配和进度，GitHub 负责 PR、检查与合并。共享文件和 18088 指定一个窗口协调，不因此组批。
- [存量任务迁移](docs/AGENT_WORKFLOW.md#存量任务迁移)复用原任务、分支和工作树。未冻结的独立源码直接提 PR，冻结且未绑定的独立成员用 `--single` 保留快照后退出组批。已集成的成员随原候选交付，已有 PR 原地返修。禁止换任务绕过失败或清理保护。只有必须一起合并的多个模块才显式选择[批量集成](docs/AGENT_WORKFLOW.md#多窗口批量集成)。涉及受管资源、专项备份恢复、部署证明或高风险不可逆操作，开始前选受管入口。后续发现这些需求时保留现场，先解决归属与保护，不补造回执。

- 用户已明确持续授权：今后本项目开发任务完成后，自动提交本任务改动、push 本任务开发分支、创建目标为 `master` 的 PR；项目规定的必需检查和评审通过、讨论已解决且满足最新基线与分支保护后，直接合并到 `master`，不在这些环节重复询问授权。用户在具体任务中要求仅本地修改、不发布或不合并时，以该任务指令为准。
- 合并后安全更新本地 `master`。本任务已合并、可用 Git 重建、无未提交改动或独有文件、未被任务或服务使用的工作树，按创建路径正常退出，不等业务上线，不以完整备份或恢复重演为前置。未归并工作、业务原件、其他任务及当前恢复确需材料继续保护；实际失败留简短原因，修正后继续。
- 此授权不免除现有验证、评审、平台归属、Actions 额度和分支保护要求；不得强推、绕过检查或伪造通过。检查失败或冲突应在本任务范围内修复并重新验证；无法解决或必需证据缺失时，保留真实阻断状态并报告。
- 部署、更新常驻服务、引入或安装新依赖、处理秘密，以及上述安全清理以外的破坏性操作，仍需单独明确授权。此授权不扩展到 tag／版本发布、系统配置、数据库迁移或其他外部协调。

### 测试临时产物与证据保留（2026-10-31 调整）

- 成功测试的临时文件不是长期证据。每个任务同一时间只运行一批 pytest；优先用 `python scripts/test_artifact_retention.py run` 一次完成登记→容量准入→真实 pytest→回收。它冻结任务、候选 HEAD、批次/最多20个用例及目录身份，运行期间持续检查 512 MiB 根和 64 MiB 输出/3 GiB 宿主空间。成功批次仍须实际退出码 0、JUnit 无失败、根外输出与同批回执 hash 一致且无占用后立即回收；失败按下一条处理，均**不等 PR 合并**。`run` 默认要求干净 checkout 与候选 SHA 一致；未提交红绿测试显式用 `--mode wip`，不能冒充 exact-SHA 验收。低级 create/admit/retire 只用于已审调用或中断恢复。
- 普通失败或容量终止后，在根外保存简短真实记录：任务、候选、批次/用例、实际退出码、结果及必要日志，缺失 JUnit 如实记录。确认本任务执行已结束、根身份匹配且无占用后，默认清理可再生临时根，owner 标记为已回收且 `outcome=failed`，不伪报通过；**无需逐次确认**。不默认保留完整失败根、逐文件 hash 清单或恢复副本。确需复现时显式使用 `--keep-failed REASON` 写明用途和原因。具体方式见[存储留存规则](docs/research-web-storage-retention.md#失败后保全并继续验证)。
- 身份不明、仍在执行或占用的根、业务原件及其他任务资源继续保护。修正错误后沿同一任务正常继续，旧失败不由新 PASS 覆盖，CI返修／模型／费用累计不清零；不靠换目录绕过在途执行、容量门或新增授权。不得仅用目录名、年龄或“测试结束”推定可删。
- 最终归档只保留说明本次交付与真实失败所需的短记录、CI/评审身份和不可替代原件。已无用途的本任务可再生日志与临时产物正常清理，不默认逐文件分类、完整归档或沿历史条款永久保留。确需选择性归档时可复用 `logs/evidence-retention.json` 及128 MiB保留集预算；历史未知归属、业务与恢复原件不能借其他批次 PASS 删除。
- 长期保留的是代码内任务报告、最终候选及 CI/评审身份、Git common 收尾回执与有界摘要、生产恢复所必需的原件；选择性归档的完整临时验证日志在 Git 最终认证及保护门通过后交给资源生命周期事件退休，`cleanup_pending` 时保留待补清。普通中间日志、下载副本、重复截图、测试夹具和缓存不因“历史”而永久保留。例外必须登记归属、用途、复核日期及容量，按[存储留存规则](docs/research-web-storage-retention.md)清单化处置。

### 每轮迭代资源收尾（2026-10-15 明确持续授权）

- 测试临时根按上节在执行结束、身份与无占用核对后回收；已合并且无用途的本任务源码工作树正常退出。源码清理、上线验收与业务资源回收分别记录，不互设无关前置；实际回收记录前后可用空间，未完成项留简短原因。
- 本项目明确受管的`desktop-linux`与`rwb-dev-builder`构建缓存**合计上限20 GiB**。通过BuildKit引用/租约保护和LRU GC回收，使用与`rwb-docker`相同的操作锁；不手删snapshot/blob或Docker.raw，不中断运行服务。维护只临时调整已停止、身份已验证构建器的内存限额，完成后恢复原限额和停止状态；预算、身份或并发检查不通过就保留并报告。
- 自动回收本任务已退休的临时容器、经归档恢复校验的测试卷、可再生依赖、多余镜像和已归并worktree。运行服务、业务数据、凭据、必要报告、恢复归档、当前及上一通过镜像、未知归属/其他进行中任务/未归并提交继续保护；Git安全备份保留规则不变。
- 创建临时Docker资源时设置`RWB_DELIVERY_TASK_ID=<本任务ID>`或显式传入`ResourceSession(..., delivery_task=...)`；生命周期标签和精确归属随资源保存。Git入口在start/prepare/publish登记目录身份，不从名称、时间或“已停止”推断退休。
- 只清理已登记且复查身份、引用、占用和Git跟踪状态的依赖；必要证据与业务原件妥善保留后即可移出worktree，不重复保存node_modules、.venv。未知ignored路径仍阻止Git清理，禁止强删脏worktree或伪改回执。

### 单工作树 PR

存量独立任务保留原树、分支、提交与未提交工作，先核对远端和实际依赖。仅 started 未冻结者更新主线后从第 2 步接续。已冻结者按[迁移入口](docs/AGENT_WORKFLOW.md#存量任务迁移)指定完整冻结 SHA，控制器持锁保留原快照和验证时间。未满足的依赖继续等待。已绑定但未合入者先由原父批按原规则解除绑定。已合入父树的成员保留整合提交与冲突解决，继续在现有集成树和原 PR 上按受管入口交付、回收。迁移不重置失败、费用或返修次数。原 started 回执只作历史，合并后按第 4 步另核冻结头可达性，原任务的受管资源仍受保护。

1. macOS 使用 `/usr/bin/git`。先在主仓运行 `node scripts/git_safety.mjs check --project "$PWD"`，核对 origin 与默认分支、仓库维护配置和可用空间。检查失败、已有锁冲突或归属不明时保留现场。用 `git fetch --no-auto-maintenance --no-prune origin master` 更新基线。先确认任务名、远端分支、路径均无冲突。由 Harness 从最新 `origin/master` 建立一棵独立工作树，或使用 `git worktree add --no-track -b "codex/$TASK" "$TREE" origin/master`，二选一。核实 Git 登记与基线，在任务上下文保留仓库、分支、路径和目录身份。不要再运行受管 `--start`、`--ready` 或 `--prepare`。
2. 在该树提交并对最新基线到 HEAD 的完整差异执行[最小验收规划](docs/AGENT_WORKFLOW.md#最小验收规划verification-planning)。只跑命中门和必要的相关回归，复用同一候选的有效证据。核对 Actions 预算与分支归属，按实际分支显式推送，如 `git push origin HEAD:refs/heads/codex/$TASK`，不设置 upstream。以原分支直接开目标 `master` 的 PR，绑定独立评审和 CI 到确切 HEAD。复用原生检查链接与一份验证记录，不增加父任务或重复登记。
3. 交付以合并为先。检查完成事件到达即复核该头独评、讨论、平台门与保护，通过后立即普通合并，不等同批其他 PR。多个已绿 PR 逐个刷新，优先解除后续依赖。落后主线按[分级复用](docs/delivery-preflight.md#主线更新与分级复用)核对，只有新头的 `checks` 可引用可追溯的旧合同结果。返修在原树追加提交。主线前进时在原树合入最新 `origin/master`，冲突保留现场处理。重新规划完整差异，重验受影响部分与新候选要求的全部门。旧结果只作参考，不能当作新 SHA 通过。合并前复核预算、远端基线、PR 头、评审、讨论、所选 CI 及分支保护，使用绑定预期 HEAD 的普通合并，禁用强推和管理员绕过。
4. 合并后安全快进本地 `master`，UI 先切回主仓。核对 PR 已合并、实际树头是最新主线祖先、Git common 与原登记的路径、分支和目录身份一致。在任务树根用 `git status --porcelain --untracked-files=all` 和 `git ls-files --others --ignored --exclude-standard -z` 确认均成功且输出为空。确认无锁、进程、预览或其他任务占用，必要证据已保留。由创建方非强制回收，原生 Git 在主仓 master 上用 `git worktree remove "$TREE"` 和 `git branch -d "codex/$TASK"`。任何不确定或失败均保留并说明，不强删或直接删目录。

### RWB Git 完整性与安全交付

- macOS 受管交付通过 `node scripts/git_safety.mjs delivery --project <RWB绝对路径> --task-id <任务ID> <动作参数>` 执行，使用 `/usr/bin/git`。控制器和资源内核使用仓库内 `scripts/vendor/leon-engineering/` 的已核验固定版本，保留历史回执与账本接续。开始任务先运行该入口的 `check`；具体流程见 `docs/AGENT_WORKFLOW.md`。
- RWB 共用 Git 目录的本地 `gc.auto=0`、`maintenance.auto=false` 由 `configure` 备份原值后设置。维护与并行开发分开；禁止在有并发写入时执行立即 prune、repack 或直接删除 `.git` 内容。入口不执行对象维护，也不因遇到锁而自动删锁或终止进程。
- 受管源码工作树清理复用原 GitSafety 的 `delivery --cleanup`，核对本任务归属、合并、clean 状态和无占用后，用非强制 Git 命令退出；不另建临时检出、不默认制作完整备份或恢复重演。回执明确 `cleanupScope=source`，仅代表源码工作树与任务分支退出。业务迁移、实际恢复需要的对象按各自明确需求保全。禁止直接删除工作树目录、强删分支或手改账本。
- Mac mini 新建 Git 安全备份通过正式 CLI 的 `--backup-root /Volumes/WorkDisk/Data/RWB/git-safety` 保存到已核验的 WorkDisk；同一任务后续命令沿用同一根。CLI 校验固定 APFS UUID，缺盘或身份不符时拒绝写入。其他平台未指定参数及历史恢复点仍使用 `~/.codex/backups/rwb-git-safety/`。依据用户2026-10-31事件清理方案，新登记且完成交付的普通恢复点不再等待7天，满足全部保护检查后轮转，并始终保留最新2个验证通过的恢复点；未登记历史存量先核对并逐类批准。使用v2独立共享对象/文件存储，相同现场复用已验证恢复点。轮转使用原正式入口和备份锁；已验证且可重建的普通恢复点复用有效结果，不将每次完整恢复重演作为默认任务清理前置。实际业务迁移或恢复验收仍按具体需求执行；未提交、未归并、活动、未知归属及独有保护锚点继续保留。2026-10-14对象修复隔离备份不迁移、不删除，仍须另行明确授权；对象丢失原因仍未确定。交付与清理状态分开，欠账后续事件补清；完整协议见`docs/resource-lifecycle.md`。
- 该入口的仓库级锁只约束采用入口的操作；Codex 内部 Git 操作和直接执行的人工命令不因此被完全接管。仓库迁移、全局工具配置和常驻服务更新仍须单独授权。

## Reusable workflows

- UI 迭代：`.agents/skills/ui-iterate/`
- 最小修复：`.agents/skills/bugfix-minimal/`
- 交付检查：`.agents/skills/ship-check/`

## Desktop cross-platform delivery (mandatory)

Applies to `src-tauri/`, `desktop/`, `scripts/desktop/`, desktop configuration and paths, sidecars, installers, updates, Excel/Wind integration, and any change that could affect desktop runtime behavior.

Current phase boundary: product iteration is Web-only until the user explicitly reopens desktop work. Changes limited to `app/web/`, `app/research_web/`, general Web API/runtime code, shared Python/Node dependencies, or Web documentation are not desktop deliverables and must not trigger sidecar, Tauri, installer, or native desktop CI acceptance. The desktop rules below apply only when the task explicitly targets desktop behavior or changes a desktop-owned path such as `src-tauri/`, `desktop/`, `scripts/desktop/`, or `services/desktop_platform/`.

1. Mac local development and tests do not prove Windows support; never claim Windows has been verified without native evidence.
2. Each platform task owns only its native checks and corresponding GitHub CI. The Windows device task must cover dependency installation, Python sidecar build, Tauri Windows installer build, and basic startup/health checks; these are not completion gates for the Mac task.
3. Before releasing a platform build, its device task must complete an installation-level smoke test on that platform. The Windows task owns real Windows smoke tests for Excel/Wind, permissions, upgrade, and installer changes. Missing Windows evidence blocks Windows release readiness, not Mac task completion.
4. Build sidecars natively for each target platform; never reuse a macOS binary on Windows or the reverse.
5. Follow the support matrix and acceptance checklist in `docs/desktop_packaging.md`, and update that document with relevant changes.
