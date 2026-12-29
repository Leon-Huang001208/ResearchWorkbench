# DataHub、研究资料与实际文件

知识库普通会话的离线引用必须仍在当前库发布，文档标识、路径、版本和原件摘要均须匹配。离线列表隐藏原题名和片段。停用同步不会删除已保全的材料。

仓库查询将数据行与冻结原件作为同一份结果返回。组装期间读取权或导出权失效时，两者一并拒绝，已保存的历史事实保持不变。

`research_project_plans` 保存计划文本及引用，冻结实验以实验 ID 和版本绑定。知识证据仍在原账号保存，读取摘录时核对分块摘要，下载时核对原件摘要。网关只对已授权的同范围清单计算留存估计。

网关从当前启用的主管理员身份读取[系统观测](../../research-web-system-observation.md)，在读取 WorkDisk 前后复核授权。实验交接仅把核实的冻结样本写入草稿，保留实验版本和成员摘要。

草稿目录中的账号、请求键和原始指纹用于恢复中断的幂等索引，简报写入失败会回滚对应期次。

期次内的 source_citations 保存来源标签和取值，通用期次响应会剔除该字段。分析账本保留引用摘要，旧记录缺摘要时须重新分析。

冻结清单用 `document_ref` 串联文档和摘录。同一原件的不同发布路径或不同分块摘要分别保留，原件按字节摘要共享。回撤复算保留逐点修订、时点和公式摘要，调用方负责重新授权。

观察池执行同时保留名单快照与独立回执，重试不以新名单替换原记录。笔记引用按空间隔离。历史指标按披露或系统获知时点选择版本，来源和公式冲突保留缺口，选版本身不授予回测资格。


旧资料预检按清单核对原件和阅读依据的摘要。观点另需作者和撰写日期，历史分析另需版本、快照、时点证据和截止前可用时间。正式引用同时要求两组材料和审批证据。详见 [CLI 示例](../../modules/app_cli.md)。

账户索引 external_project_tasks 仅保存选中文件的会话、标识与摘要。交接时重验项目和原文件版本，最多 16 件，合计 96 KiB。成果以文本保存，所属会话永久删除时同步清理。

> **2026-12-22 资讯中心缓存与外部媒体源清单**：`app/research_web/datahub/external_sources.json` 扩展至 69 个外部来源（含资讯中心全部 25 路 HTTPS 外部媒体源），不保存任何凭据或私钥；`app/research_web/discovery/news-center.py` 在当前账号存储根 `<store_root>/discovery/news-center-cache.json` 原子写入 48 小时滚动窗口 SWR 缓存（零数据库迁移、非主租户 fail-closed 不访问宿主机外网或共享缓存）。

> **2026-12-29 报告库只读材料视图中文标题补全**：`app/research_web/report_workflows/knowledge_views.py` 与 `app/research_web/fingpt_harness/library_picker.py` 在列出已生成报告产物供 FinGPT 材料选择器引用时，优先读取 `draft_manifest.name` 作为可读中文展示标题，不改变报告工作流存储路径、版本校验或只读边界。

## FinGPT 会话资料与导出

FinGPT 聚合的研报按标题去重，快照行号与送入模型的顺序分开记录。PDF 首页形成独立证据并保存文件摘要。本机认证信息和其他会话的文件路径不得进入证据。

中国宏观补查在同一会话保存一份概览，每个指标使用单独的快照行号。发送给模型的日期列表只含请求期内的有效观测，引用仍指向对应指标原行。主源失败回执独立保留。

DataHub 把已获准的查询保存在所属会话。文档类查询将行号与来源编号关联，参考文件按本轮实际展示的文档打开，底层证据仍绑定同一会话快照。`skill_library` 为项目内声明式配方，回放与原库独有指标受本机边界约束。Agent 在 `.control/FinGPT-<task_id>/` 下写入版本化 Markdown 任务清单、笔记和最终报告。文件写入由 Host 固定名称并拒绝链接。续写期间原材料保持冻结，无新增检索。聊天工作稿不走正式文件下载，用户可从当前会话按可见内容导出。前端展示和打印内容来自会话消息，正式报告是否绑定仍由原有交付和质量流程确认。

国金港股指数日线按原交易日和币种保留有效收盘及可用的开高低价，缺项保持空值。发布前回溯记录不证明当时可得，仍禁止正式时点回测。详见[指数覆盖](../../overseas-indices.md)。

自选拼音缩写在读取列表时由当前名称推导，存储的名称、代码及列表顺序保持原值。

工作台目录与 DataHub 直接查询共享国金美股 `SecuMarket` 清单。直接查询先确定唯一在市身份，才用 `InnerCode` 关联日线或概念。目录缓存与资料快照沿用各自的有效期。

国金美股按代码查询与全量、优先目录共享本账户的撤权记录。单一 `SecuCode` 结果不写入这两个目录，拒权后两个目录的旧快照一并失效。

国金港美股票目录使用新的退市日期缓存分区。旧版股票快照需要重新加载，原授权失效记录继续生效。热缓存和过期快照在读取时按交易所当地日期排除已退市项。资料查询的外层 DataHub 快照仍按原有效期复用。

`rwb data run` 的 JSON 输出保留结果中的 `pagination_complete`、`provider_total` 与 `pages_fetched`。旧结果缺少的字段为 `null`，`--limit` 只限制本次展示的行数。

常驻切换预检只读检查 `server/users/<用户>/state/owner.json`。预检拒绝时，部署和回滚不会创建新的 `resident/deploy-journal.json`，中断恢复会保留已有日志。只要该日志存在或为符号链接，`resident status` 就报告 `recovery_required`。中断恢复写回 `server/resident.json` 时，仅当 `prev_slot` 与 `research-web` 目录 `st_ino` 及属主严格一致时刷新跨重启变化的 `st_dev`。

纳斯达克 100 的详情缓存和新自选使用 `NDX.GI`。读取旧自选时按组识别 `NDX` 和 `US.NDX`，无需批量重写存储。

`get_index_quote` 将 `refresh` 保留在 `BusinessQuery` 上。核对数据时仍以返回的来源和时点为准。

指数成分的 `arguments.as_of` 表示成分生效日。快照仍按实际查询时间留存，分页从 1 开始。

港股个股的三位价格显示只在浏览器格式化，日线快照保留原始精度。

国金港股按 `STOCK_CODE` 查资料，筛选有效普通股后才使用 `COMP_CODE` 查询财报。原表中的公司代码可能属于非现金分派记录。

华源 `score_hk` 在 MySQL 查询边界将 `00700.HK` 映射为 `0700.HK`。原件保留供应商 `S_INFO_WINDCODE`，资产目录仍用五位代码。

国金事后还原仅保留命中行，隐藏当前标志和未来退出日，修订日单列。基金持仓使用 `fund_weight` 小数比例。

> **2026-12-17 场景二 Windows 私有文件原子写入与客户端数据桥打包边界**：`runtime_mode.py`、`runtime_endpoints.py`、`control_origin.py`、`datahub/security.py` 与 `setup_web.py` 在 Windows 上保持既有状态文件、endpoint 记录、control origin journal 与 DataHub 私有目录路径不变，改为先施加受保护 NTFS DACL 再执行临时文件落盘与发布后 `(st_dev, st_ino, st_size, st_mtime_ns)` 身份复核；`multiuser/data_bridge.py::build_client_bundle_zip()` 保持原有客户端 ZIP 目录布局，仅修复 `start-windows.bat` 括号块语法、`py -3` 回退与 PowerShell 后台拉起脚本，不改变数据桥持久化或同步文件格式。

> **2026-12-17 安装源与跨平台文件锁边界**：`scripts/setup_web.py` 新增 `--pip-index-url` 仅限 Native Python 依赖下载（强制 `--require-hashes`），离线 `cjpy` wheel 继续保持 `--no-index`；`local_store/workdisk.py` 与 `pit_cockpit_routes.py` 的锁实现改为 POSIX `fcntl` / Windows `msvcrt` 条件导入且双缺时 fail-closed，不改变 DataHub 数据源或文件存储布局。

## 聚合数据的缺失与空结果

读取 DataHub 响应、研报元数据、日历事件和报告配置时，先确定字段是列表还是映射，再取其中的值。显式空列表可以表示无匹配结果。AIHOT 的专题和日报各自返回数据，空字典也是一次成功响应。一侧失败时保留另一侧结果，两侧都失败时优先报告专题侧的 `AihotRemoteError`，否则报告远程服务不可用。

## 财报修订与接收证据

`financial_records_pit` 保留原表结构。报告期末、公告披露、来源可取、个人收到是不同事件。现有写入可能覆盖同主键旧值，当前知识索引也无法恢复已被改写的正文。核对[历史可复原条件](../../research-web-history-replay.md#识别无法复原的历史)时先查原件与版本，再判断能否重算。

**[多用户个股估值](04-api.md#多用户个股估值)** 的共享记录由服务端按授权注入，不触发采集。试点授权、在途任务和个人执行确认计数只驻留当前网关进程。重启后旧授权实例和任务失效，计数重置。本人查询只允许原请求在有界等待期间持有返回值。网站不将其写入仓库、快照、会话历史、导出或共享记录。释放引用无法保证物理内存立即清零，用户电脑的授权缓存仍按本地规则管理。

> **2026-12-13 WorkDisk `research-wiki` Phase C2 衍生数据与投研底稿边界**：WorkDisk `/Volumes/WorkDisk/Data/RWB/research-wiki/`（持续校验 APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51`、零原件 PDF 拷贝）在既有 2 层浅目录内新增：`00-intake/chart_specs/`（837 份 P0 深度研报 L0 抽取的 536 份 `chart_spec.json`、`catalog.json` 与 `l2-approval-queue.json`）、`00-intake/live_frameworks/`（Option-A 统一仓自动刷新的活图表 `.live.json`/`.live.html` 升级快照）、`00-intake/hotfolder-state.json`（热文件夹 SHA-256 幂等账本）以及 `06-methodology/xhs-audit/`（小红书 157 博主红黑榜 `xhs_red_black_ranking.md`、流派打假卡 `xhs_tactics_audit_cards.md` 与 `xhs_audit_summary.json`，强制标定 `source_tier: social` 与 20 个 `crawl_gap` 月）；仓库内新增 4 套标准化 `.xlsx` 模板于 `templates/excel_models/`，不含任何凭据或私有数据。

> **2026-12-13 WorkDisk A 股 PIT 研究湖 V2（Option-A 统一湖）与原子切换边界**：外置 WorkDisk 根 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/`（强校验 APFS 卷 UUID 与 `lake_write_lock` 文件锁，与 `~/.research-workbench/research-web` 状态根物理隔离）升级为 Option-A 统一标准布局：`lake/research.sqlite3` 承载 **19 张核心标准实体表**（+6 张扩展领域表）、**6 张治理表**（`data_catalog` / `sync_runs` / `sync_watermarks` / `sync_checkpoints` / `sync_gaps` / `raw_originals`）与 **`dq_quarantine`**；强制 `bars_daily_raw`（不复权 OHLCV）与独立 `adjustment_factors` 物理分表（动态前/后复权）、`bars_minute_raw` 仅作近窗口热缓存、非行情表强制 `business_date + available_at + pit_basis` 5 级 PIT 口径并由 DQ Firewall 6 项硬校验准入；同步导出 41 张 ZSTD Parquet（`lake/{bronze,silver,gold,governance}/`）与 `lake/research.duckdb`（47 视图），切换前在 `lake/snapshots/research.pre_swap_*.sqlite3` 保留完整回滚快照，并通过 `LEGACY_COMPAT_VIEWS_SQL` 维持 F9 API / `/mcp/harness` 零中断读取。`app/research_web/local_store/reader.py` 与 `app/research_web/datahub/__init__.py` 按 `plan_read_through` 实现历史窗口毫秒直读、缺失区间按 `trading_calendar` 补拉拼接，以及 `market_snapshot`（`get_stock_quote`）与 `refresh=True` 强制直连上游；不修改账号 `accounts.sqlite3`、会话原件或旧冻结快照格式。

> **2026-12-11 `accounts.sqlite3` 增量表 `mcp_api_tokens`**：持久化个人 Harness MCP PAT 的 SHA-256 哈希与元数据，支持按账号外键级联删除及改密/停用自动吊销。

> **2026-12-11 `accounts.sqlite3` 幂等迁移**：`accounts` 表新增可选唯一 `email` 列及部分唯一索引 `accounts_email`，启动时自动为存量库补列，不破坏现有账号数据。

> **2026-12-10 数据文件兼容说明**：本轮宏观指标中文化与知丘研报/纪要聚合不改变持久化文件格式或落盘路径。

> **2026-12-07 账号凭据库与前端工作区边界核对**：`AccountStore` 沿用现有 `0o700`/`0o600` 权限 SQLite 账本新增 `change_password`、`active_session_count` 与 `revoke_other_sessions`，仅存密码派生哈希与会话令牌摘要；DataHub 快照、用户工作区文件隔离与实际文件交付契约保持不变。

> **2026-12-03 Phase 2 快照作用域与目录迁移边界**：`datahub/snapshots.py` 新增 `"cli"` 至 `SYSTEM_SCOPES`，使 `./rwb data run` 将冻结快照与行数据隔离写入 `datahub_system/cli/`；`app/research_web/runtime/datahub-tools-schema.json` 作为 checked-in manifest 承载 52 工具的 DSH 合法 JSON Schema 投影；`CapabilityCatalog._migrate_datahub_canonical_tools` 在加载时按 Skill 先于 Workflow 顺序将内置旧 `datahub_*` 工具依赖迁移至规范 52 工具并保留 `RECEIPT_GATED_SKILLS` 禁用态与历史会话/Automation 只读回放兼容性。

在 `<home>`（可通过 `RESEARCH_HOME` 指定）下引入不可变发布布局与单源运维配置：`<home>/releases/<sha8>-<ts>/`（内含只读槽位元数据 `.rwb-release.json`、已安装 `.venv` 与 `qa-dist`）、原子符号链接 `<home>/current` 与 `<home>/previous`、单源运维配置 `<home>/resident/service.json`（同步至 `install/manifest.json` 与 `server/resident.json`，空 `weknora_origin`/`weknora_oauth_origin` 不落盘）以及 Phase 2 切换事务日志 `<home>/resident/deploy-journal.json`。`.rwb-release.json` 同时登记在仓库 `.gitignore` 与槽位 `.git/info/exclude` 中以保持源码树干净检查通过。

联合升级可显式核对落后的受管验收基线。原 journal 同时记录正在运行的提交和上次验收基线，
以正在运行的源码及 wheel 作为故障回滚版本，成功后才更新验收记录。网关冷启动时，
Phase 6 股票新闻的验收模式检查延迟到实际取数入口，数据请求、快照结构和凭据路径保持原契约。
详见[常驻基线修复](../../research-web-gateway-upgrade.md#两端已运行同一版本但验收基线落后)。

G2B release 的源码、镜像摘要、stage 接受与切换计划存于管理员控制目录，原实例数据、缓存、模型密钥和日志卷保持原绑定。Hot SQL 和格式源码只识别兼容性，不由发布自动迁移。

附接 MCP 保全的限定 preparing 恢复只在原维护围栏内复核已保存的前版配置、健康及账号保全。
配置或前版复核失败时保留原 gateway upgrade journal，且不进入 checkpoint／停机／切源；
成功才删除准备记录。账号数据库、日程、业务索引与原件沿既有保全格式读取，不迁移或重写，
完成后回滚仍按其当前目标方向处理。见[围栏内复核](../../research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

管理员 `build-queue/` 只保存私有任务/工作树/提交/固定选项及状态、独立完成回执和通知建议。
队列目录与归档上下文父目录0700、记录0600，不保存模型凭据或业务内容；
临时上下文来自提交归档，异常遗留保全，不迁移原实例账本、账号库或数据卷。

本地知识库升级的私网路由预检失败发生在服务切换前，不借此初始化、迁移或重写账号资料。
固定路由修复后仍须通过原全账号保全；WeKnora数据库、同步版本、会话命中原件和报告引用按原根保留。
部署路由是否合规不能证明来源时点、金融口径或正式报告资格。

Stage 注册恢复仅复用归属一致且未引用的四个空卷；非空卷保留并报告错误，已有账本和业务数据按原逻辑读取。

Stage 交接将原始账本逐字归档并读回校验，旧容器、凭据及数据卷保留，独立交接字段绑定审核原件。

FinGPT 完成切换时保留带摘要的私有回滚材料。显式回滚在两入口排空后冻结当时的账号与会话证据，保留切换完成后新增的数据。

旧 Git 工作树退役前，用独立临时检出复核可重建内容和索引。Git common 内保留版本、路径、退役回执及必要验收证据，回滚轮子原位保留并复核 SHA-256。业务数据、云盘占位文件及未归类的本地内容不进入退役白名单。

长来源分段传给模型。逐页重组应与原件的 SHA-256 一致，下载仍走原会话文件接口。

正式策略回放从用户提交的冻结 ZIP 记录摘要和运行配置。原行情归档与各账号的历史业务索引继续保留。

Docker 开发构建把完整镜像 ID 写入管理根的 `dev.image`。此登记独立于研究资料和账号数据卷。

Radar 时效升级保全原两条失败 Run。修复后的来源冻结与模型回执追加到同一 Bot 历史。

Research Bot 分别保存 Radar 缓存状态、来源批次时间和实际准入依据。缺少缓存标志仍记录为 `not_reported`。只有来源报告的有效生成时间可以单独证明批次满足时效要求。

Research Bot 受管升级对账原全账号业务索引、档案、事件和模型设置。轮子及源码回滚沿原事务，用户数据保留在原根。

结构化结果中的 sourceIds 仅接受本次冻结资讯 ID，方向、置信度或观察区间需要至少一条冻结来源。获准工具返回的其他资料可在原研究会话查看。

Research Bot 沿账号 Discovery 读取近 48 小时的匹配资讯，以原件摘要和定义生成比较身份；冻结资讯、运行结果与技能加载记录保存于账号原有 Automation Run。列表只取摘要，按 Bot 分页读取运行资料。

APFS 卷 UUID、目录 inode、创建时间和所有者存入私有常驻身份记录。重绑只改配置的设备号，业务数据根原位保留。

财经日历只在账号 Host 内保留有界短期快照，不写研究索引、交易日历缓存、周报底稿或业务数据库。

首批公告和可复算原值保存来源原件、覆盖与取得时间，未核实的收市状态或评分资格继续保留缺口。

市场V2切后先确认两个源码工作树干净再安装轮子；个人DataHub原件、档案和账户索引沿原保全检查。

私网明确动作头不包含来源凭据或数据数组，不能将浏览器材料提升为可信/PIT输入。
事件更新仍保存原件、来源版本与个人记录；本修补不迁移或重写既存业务库、档案和市场缓存。

global-v1 九指数保存于原账号 market-cache 的独立分集，不写入固定12指数仓桥，也不改变
研究仓 schema。腾讯原生 OHLCV、未完成日线、源量单位及取得时间保留；本币价格指数
和今日取回的历史行不获得股息、汇率或历史 PIT 资格。事件与评分原件沿原个人归档。

## WeKnora 资料证据（2026-11-06）

反查沿用冻结清单里的标注顺序和转述链。读取时计算位置，筛选后保留原编号，无需新建反向索引或改写历史清单。

`KnowledgeStore.read` 先校验冻结清单，再在 `evidence` 返回值中设置 `historical_eligible=false`。当前研究和报告范围共用这一读取规则，旧清单不回写，内容寻址 ID 和重试标识保持不变。团队交接读取服务端索引的内存快照，按资料库、文档及原件和分块摘要复核来源，不在账号目录另存团队清单。

L1 从已登记的当前原件按需派生文本片段，引用绑定来源、路径、版本、摘要、解析器和行与字符位置。正文不另落盘。

L0 引用登记沿用账号同步库的 files 和 versions。相同路径及 SHA-256 重放不增版，异路径保留独立条目，同路径变更沿版本号追溯。仅登记版本为 registered，稳定计数从零开始，未列入本批的路径保持原状态。账号同步库的 `settings` 保留最近 32 次登记摘要，与文件版本在同一事务内写入。

单轮研究的 `knowledge_scope_id`、完整请求摘要和实际提交摘要保存在原账号 Store 的同一提交回执，`knowledge_single_turn` 与回执一同保存，写入失败恢复原会话状态。正式命中仍是内容寻址会话 receipts，附 scope 和原生 grant 身份；读取时同时复核当前授权与实际原件／分块。此分支可以使用已批准的多库范围，不把同步单库清单当作授权替代；普通 current 的版本和回执保持，旧记录无需迁移。来源时点及正式报告资格不由 grant 自动提升。[单轮合同](../../research-web-weknora.md#host-批准范围的单轮研究)

用户可在冻结时将提出者、陈述类型、支持或反驳立场及转述路径绑定所选命中。标注纳入不可变 evidence 清单，不另建索引，不回写原件。

账号数据根的 `knowledge-backend/` 惰性保存绑定元数据、内容寻址 scopes、会话命中 receipts 及 evidence；owner 由服务端 Store 根摘要派生，不接收客户端 owner／root。JWT 只进入独立凭据后端。scope 绑定上游 origin、用户／空间、报告期、显式确认的时间证据、下载原件 SHA-256 与完整分块指纹；上游 file_hash 是 MD5，不能冒充此 SHA。

证据冻结独立写入所选原件及精确分块，先复核范围和字节，再原子发布 manifest；后续删除／重解析不改旧证据。原件每件8 MiB、事务32 MiB、manifest256 KiB；单次超限拒绝，pending 中断目录按未知保护。保全持锁流式校验历史文件，不把64 MiB作为整个历史的准入上限。现有私网全账号保全包括这些记录和文件；Doctor 不创建根、不读凭据或联网。旧会话附件、DataHub、档案与报告资源不自动迁移。[合同](../../research-web-weknora.md)

固定资料目录经 owner／JWT／workspace／自有知识库绑定后，`knowledge-sync/state.sqlite3` 保存可变观察状态、内容快照、版本与 tombstone，纳入独立保全摘要。写入按实际卷余量准入，数据库或历史总量没有256 MiB上限。目录逐文件有界检查，单件8 MiB、跳过条目128条，不以1000文件／64 MiB限制整个目录或历史；公平游标每轮最多处理8个待传／待解析版本并审计1个current，扫描失败不凭残缺集合撤回资料。新版本仅在解析完成和原件复核后切为 current，失败沿用旧 current，删除保留旧快照和冻结历史。会话 receipts 固定命中原件／分块指纹，当前材料未知来源时点，始终不授予历史 PIT 或正式稿资格。

统一导航v4保留64MiB严格业务索引、全部账号、@events及@dossiers原件和原模型配置；不迁移数据库或删除历史。固定previous与payload的产品字节，永久恢复源码不可随开发worktree清理；旧网关配置和双向实际MCP=False分别核验。

## 固定事件部署的全账号保全（2026-11-05）

事件部署继续使用全账号业务索引，并把 `@events` 纳入前后保全与恢复比较：个人事件库、原件、初始化及资格对账标记均属于业务证据。不能以新版本尚未创建事件库为由抹去既存标记，也不能通过删除历史、账号或重建空库使差异消失。

事件源日程离线证明必须明确 disabled；WAL／SHM／journal、孤儿标记或未知元数据先阻断，不做隐式 checkpoint 或清理。正常切换和失败恢复均重验冻结证明与业务范围，保持已查看／开封区间历史；固定源码部署不会授予数据迁移或资格重置权限，见[源码与恢复边界](../../research-web-source-migration.md)。

连接器类聚合原MCP安装、DataHub来源和本机配置；不迁移数据、凭据或快照。工具详情展示原ID及权限，安装或可选不推导实际来源可用。

事件研究在个人根新增 `event_timeline/` SQLite／不可变原件与初始化标记。归档、试验、封存、
打开记录、紧凑六维历史和来源任务随同保全；恢复不能回退既有holdout历史，未知来源恢复增加
资格对账标记并保持正式准入关闭。DataHub原件注册只收本账号引用，不接收客户端PIT声明。
数据流见[事件研究图](../../../outputs/research-web-architecture/14-event-research.html)及
[集成合同](../../research-web-event-research.md)。

## 批准冻结材料的外部读取

原 `rwb.read` 四工具的白名单继续绑定账户、上下文、对象及原件 SHA256，只读批准的公开／合成冻结材料且不触发 Provider。另行同意 `rwb.data.configured`（或兼容历史 `rwb.data.query` 授予的 `status`/`cancel` 读取）后，账号 Host 在原 Store 登记 grant 专属数据上下文，经原 DataHub／Provider 执行查询并保存 manifest、rows 与 raw；status 返回前核验归属及摘要，撤权后不返回内容，不把这些结果自动加入旧四工具选材。该 Store-only 上下文不创建 DSH 研究会话；RWB 保留来源、单位、日期、缺失、coverage及PIT语义，`provider_defined` 和当前vintage不因取得文件就升级为已核单位／历史可得。没有新增存储服务、OCR或转码。见[只读合同](../../research-web-mcp-facade.md)与[查询合同](../../research-web-mcp-datahub.md)。

## 交付日志与业务文件分离（2026-10-31）

`logs/evidence-retention.json` 对新交付任务的测试输出逐文件声明保留/丢弃，丢弃只接受通过的 JUnit 与固定哈希；归档保留集上限 128 MiB。它不扫描或删除 DataHub 原件、报告、会话、用户资料、数据库、供应商数据、Git 恢复点或 Native/Docker 生产恢复目录。历史任务缺新模式仍按原 ledger 保留，未登记业务路径不得以“旧日志”名义清理。

## v5 handoff 制品与业务文件分界（2026-10-31）

后继在原私有维护根保存 `resident/artifacts/<db2>/executors/<sha>/stage.json`、小型 pyz、`resident/handoffs/<txn>/` 的原 journal／身份／意图和完整终态回执；不复用或覆盖旧 executor、旧 source 与旧恢复原件。大 predecessor／handoff envelope 保留原 16 MB journal 例外，stage 和小控制记录仍受 1 MiB 门限制。历史目录 rename-only 预算与配置 copy 512 MiB 门分开，不能只提高备份常量。

当前 account DB、binding、索引及 catalog 仍按原冻结的 15 账号保全，模型和非试验业务值不因 fresh retry 重置。缩减到 admin＋新 test 不是 v5 数据迁移，须在本事务终态后独立操作；不把资料归档当作 Word／模型质量或现场恢复证据。文件身份、容量和恢复范围见[successor 合同](../../research-web-trial-successor-handoff.md)。

## 试验退役保全文件（2026-10-30）

`trial_discard_backup` 按已验证账号映射保全账号数据库、resident 绑定、业务索引（含模型设置）及存在的 `report-workflows/catalog.json`；只读预览不输出模型值或正文。使用固定目录描述符与 no-follow 校验，最多 64 个账号根、512 MiB 聚合源文件，备份后保留 2 GiB 空间并实际恢复比对。该辅助库自身不覆盖会话目录。

完整操作员另以 inode 日志归档已授权、确认归属的会话目录，并记录关联生产者停用决定。目录替换、未知生产者关系或新工作拒绝变更；已提交丢弃不随代码回滚恢复，人工原始数据恢复保持离线及栅栏。数据保全回执不等于现场恢复成功，见[完整保全范围](../../research-web-trial-discard.md)。

导入核心增加TypedDict与参数/返回注解，标准与check-untyped-defs均检查5源；仅类型与必要exact/selected收窄，不增加业务字段或更改持久schema。换账户清客户端File/字节/选择/键，后端账户root与回执隔离保持。

自选创建后的前端metadata同步不增加持久键：创建仍走原Store API，原目标存在时保留选择与File；只有显式切换目标才使导入预览失效，重新冻结与提交仍沿原摘要校验。

自选导入在原index.json增加有界watchlist_imports：30分钟预览、8MiB总预算/20活动预览、不可为腾空间删除的已提交幂等回执。目标与回执同save；Store实例共享RLock阻止后台files线程偷发布失败批次，回滚只恢复本批两个引用，保留其他文件/会话。原Store无父目录fsync、不保跨Host；完整JSON备份须验证字节/权限，SQLite备份不覆盖。详见[合同](../../research-web-watchlist-import.md)。

报告生产新目录和标签仅投影既有 Report Workflow 索引、配置版本及 Run；无新数据文件或格式。深链接 run 标识属于当前项目才显示，缺失不会回退其他记录；旧记录不重写。

Native实际产物与Host接纳分开：同task取消先接受时，原pack/method execution仅记cancelled及真实
Native completed原结果，不发布新的saved资格；现有文件不删除。先已saved的记录及制品hash/readback
不被后来取消倒改。共享判据只消费服务器当前任务回执，不增Store/SourceProof/schema或第二事实库。

## 研究场景与来源链（2026-10-27）

八场景沿现有工作台交接写入本人会话的冻结上下文；62／78 对照仅为静态参考。资料、实际原件和衍生报告继续留在原文件／DataHub存储，不建设第二正文库。新交接记录完整来源链；多次及旧式衍生交接、发送、行读取、文件预览与下载均重新核验祖先权限、版本和原件。软删除保留验证，仍被引用的祖先由既有保全锁阻止永久清理；未知或外部缺失明确报错，不取新材料替换。

场景专用质量合同 schema2 冻结上下文与全部必需能力的版本／编译摘要／资源身份，旧 schema1保持。要求的能力与实际加载回调分开，不靠方法名或文件自报质量通过。`asset-research-workspace/v1`只是一份有界、严格的研究资料格式；摘要、比较与关系通过原件定位供阅读和继续研究，资料声明不冒充独立确认事实。详见[交接合同](../../research-web-scenario-handoffs.md)和[资产研究资料](../../research-web-asset-research.md)。

分钟K派生复用asset_history快照种类、独立version和asset-history.json哈希，不进入普通原生查询缓存。原始OHLCV、量额辅助字段、字段字典、因子与输入manifest摘要一同冻结；旧观察块/日线快照不覆盖。展示缓存每账号60秒/64项，命中复核全部输入与派生授权，配置修订/日期/原日线dataset参与键。

分时新原件仍进入现有账号/session不可变DataHub快照；不写asset_history或旧观察块，不覆盖历史研究证据。60秒内存展示缓存有64项上限且命中仍重过动态授权；无业务index迁移。

天软报价单位修复只在 CJPY 0.5.2、显式沪深股票身份和实际 day 周期均核实时，为新 market_snapshot 原生 vol/amount 带出 share/元及独立字段字典证据。与原日线相同的100股/手仅在展示层执行；原始 rows/raw、旧冻结、其他SDK/资产/别名保持不变，无新节点、HTTP、依赖或研究引擎。

全市场广度组合沿原version4 journal、当前及旧恢复artifact保存前版/产品/工具身份，并逐账号核对会话、文件、业务索引、档案及模型配置。MARKET_BREADTH的前版b800和产品4c72固定，不增加数据格式或迁移；保全失败保留围栏并恢复原前版，不覆盖业务文件。

冷启动来源状态修复只初始化已有的实例内存表，不新增文件或数据库格式，不读取来源正文或覆盖冻结原件。原文缓存、来源权限与哈希绑定保持；来源请求生命周期结束后的清理不因 resident 观察发生变化。

Wind 恢复预检只读取现有账号、业务索引和完整保全快照；严格档案读取不得创建 retention 锁或 SQLite sidecar，无法证明不写时拒绝。普通部署快照的原默认行为保留。本轮无新数据根、快照格式或恢复 journal，旧报告和输入字节继续保护。

v2沿原固定seal/intent/receipt与原目录CAS，只改变操作员验证顺序。身份预检不修改旧Run；领域动作仍保留unknown、原failure、输入、SID和冻结日期，回滚代码不逆转已授权控制决定，数据根与存储结构不变。

weekly-rpc-attempt.json保存在Host私有Run内、模型workspace之外，O_EXCL/NOFOLLOW、类型/大小/私有权限与fsync读回约束保证不被替换。冻结scope绑定context/snapshot/版本/owner/model；Host materialize后的工作簿与Session副本核同一字节，模板资产仍核原资源hash。脚本的weekly输入策略只对冻结文件授literal读，不自动授读后来新增inputs。

行情条与成交量副图的手/万/亿只为纯展示投影，已确认股单位的A股按100股/手显示。原OHLCV、MA输入、量额、复权因子、筹码和旧冻结快照保持原值/原单位；未知单位不借别的快照推断，缺失与真实零保持区别，无存储/API迁移。

全市场预览组合部署保留原用户根、全部会话/模型、业务索引和档案；操作员只沿原日志、事务journal、当前/上一轮wheel与恢复artifact写入。新profile不引入持久schema、数据库启用或迁移，固定旧/新代码身份后按原恢复验证切换。

V9的16MB单job界限仅适用GitHub CI日志解压，不改变64MiB业务索引、账号/档案保全、原始金融快照或数据库。日志CRC、UTF-8、完整流和总64MB展开检查保持，实际业务保全须切换后核对。

资产V8复用全账号业务索引及dossier内容保全，保持缺失/空值区别、64MiB严格读取和内容寻址恢复；不迁移数据库、覆盖旧冻结证据或改动外盘。仅安装清单按固定目标锁同步，原凭据和业务文件保持原位。

历史周报保留真实historical_recheck、采集开始/冻结时间与不可变Run资源，不把事后数据改写为当期快照。规范正文仍唯一research-report.json；Host在最终文件SHA前加可见历史注记并独立读回校验。旧模板、底稿及上一正式稿不变，Run用途和派生receipt沿原文件流绑定，无新数据库。

资产历史读数“幅”在浏览器合并百分比和价差文本；不修改日线/聚合值、JSON字段、快照版本或冻结文件，旧观察及研究交接保持兼容。

华安 v2 保持全账号索引、原始文件、会话和模型配置保全，并使用组合产品已有dossier数据库快照摘要；不裁剪64MiB业务读取范围或覆盖旧报告。固定产品56709a8d不等于已执行报告生产。

华安操作员复用原全账号索引冻结、64MiB业务读取和内容寻址恢复；凭据、会话、历史报告和配置保全范围不缩小，元数据小限额不放宽。固定模式自身不写新报告或取数；本期快照、规范正文、底稿及Word仍由获准后的既有Workflow版本管理，原数据图不增节点。

## 今日发现文件与元数据（2026-10-23）

Store仅首次显式prepare增加懒discovery_handoffs元数据；独立保存跟踪增加discovery_tracks与原Automation版本/运行，不保存第二份对话。原DataHub新增discovery_evidence，golddata_intel事件与报道进入rows.json/csv和私有raw（已解析detail/选择包的规范化JSON，非HTTP传输原字节）；manifest与inputs/discovery-context.json绑定会话/选材/时点/哈希。trusted_context重验全部字节，复制保留origin但无旧执行权限。来源缓存每账号有界，GET不写空索引；跟踪保存批准event_id及完整详情evidence_sha256，不依赖首页排序/60条展示边界，新增报道或已有判断改变可触发，采集时钟不触发；04图增加固定Intel读取及显式冻结资料边。详见[合同](../../research-web-discovery.md)。

SPDR四项快照沿现有provider_native_snapshot-v1原件/事实包装保存；专用source schema与单位身份、完整参数和scope分别参加索引。
写入前核对原件重解析的行、字段和四项总数，单位及各项参考日期原样保留。旧显式回执仍可读，旧未解析缓存不作为新版本使用。
冻结导出包含完整响应体与声明；首次观测不补造供应商历史公布/修订链。无新SQL表、数据根或磁盘迁移。

2026-10-23：终端Native固定部署不迁移业务index或研究仓，不把账号market-cache、持仓／预览、会话、报告、模型配置和恢复归档复制成新源。原version4全账号索引哈希、缺失／空值区别、凭据存储元数据和内容寻址恢复继续逐项校验；安装清单只按冻结目标锁同步并可精确恢复。源码来自已核验common directory下的干净目标checkout，原业务数据原位保留；当前文档补齐不是实际保全回执，见[部署合同](../../research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。

终端v2仍采用market-cache原schema1分区文件，indices:terminal-v2拥有独立键、目录版本与24身份；indices保留旧12。市场目录下analysis-observations/daily.json最多260日／2MiB，保存首次实际闭市观察，不用当前成分回填历史；portfolios/state.json最多20份已确认快照、8份15分钟预览，4MiB上限。持仓输入256KiB／500行，原子私有文件，GET不初始化。新浪日线400条按请求代码、前日及东财真实昨收交叉核验，first_observed不等于历史PIT。
构建器对账归档保存在原私有Docker管理根的`builder-reconcile/<fingerprint>/`，保存脱敏绑定、旧builder.id、buildkitd.toml和恢复journal。它不是业务快照，不读写research-web会话／模型／账号索引；失败保留现场，不声称已回滚或清理。

## 同版本筹码输入与偏好补充（2026-10-23）

`asset_history.chip_inputs` 冻结 `contract_version=chip-turnover-1`、完整状态、换手百分数单位/摘要/条数以及VWAP口径。现有输入manifest保留逐批真实来源与授权指纹；raw_rows不修改。`include_chip_inputs` 缺省false且不写入旧请求；true只在全部价格/因子/换手验证后更新规范指针，失败/取消不发布部分新行情。旧快照照常读取，不将缺换手的旧OHLCV合计冒充新版筹码。

chart_preferences可选chip_settings，缺省只在内存解释，不启动写盘；旧PUT仅panels时保留已有筹码设置。算法、衰减、峰区上下限、2/10/100龄阈值、显示层及历史叠加按账号保存，服务端严格校验，失败回滚原值。前端缓存含版本/截止日/设置；可见窗口变化只改变绘制轴，不改变所选日累计统计。源码模型显式标为自有估算；龄按已取得日线期数，不冒称Wind未知公式。


2026-10-23数值捕获仍写既有provider-native原件/首次观测槽位。official-numeric-v2和akshare-china-macro-v1只区分逻辑数据身份及新缓存合同，不迁移数据库表或重写旧包；官方与中国宏观的原始HTTP字节、字段单位、观察期及查询范围随冻结包保留；既有AK财务SDK序列化原件不冒充HTTP wire字节。GDP年内累计、月度参考期和数据库捕获时间分别表达，不能用1970存储槽位、REPORT_DATE标签或今天下载时间伪造历史披露。临时库导出恢复验证与正式存储位置/外盘迁移分开。
华安 wind_excel 从同版本 Run 读取 EDB/经济日历原生数值文件与观察 receipt；哈希、实际筛选窗口、全筛选和两页共同绑定，缺日仅接受真实空结果。在线日期行及采集/冻结时间进入快照哈希；Host 从 canonical 正文投影文件，保留旧正式稿，私有 Wind 原始数据不进公开源码。

资产v5预检曾把8.67 MB业务index交给1 MB元数据读取器而在停机前拒绝；修复仅给v5绑定既有64 MiB安全业务读取器，不扩大元数据或旧profile上限。普通文件、NOFOLLOW、大小和JSON对象检查保留，超限／损坏仍拒绝；业务索引不裁剪、不迁移，全部账号键、会话、报告与不可变快照仍按原全量保全比对。没有新持久格式或资料路径，原数据图保持。

资产交互v5部署固定当前旧版51f09与PR185产品9bc4，沿原全账号业务索引冻结、严格有界读取、版本4事务及内容寻址恢复包；不增加Store键、目录格式、数据库或资料发布路径。原会话、模型配置、账号权限、市场缓存、不可变DataHub／历史快照均按原保全比对，不裁剪或重写旧证据。v5恢复指向51f09，历史各profile恢复包保留；03／04数据图无需改变。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 该封闭部署事务本身不新增服务、HTTP、持久格式或依赖；它沿用当时已审的图与 API Atlas，不要求重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

## 资产目录与按需区块缓存

国金目录另在账号根以 `.gj-directory-<摘要>/epoch` 记录缓存代次。摘要绑定凭据服务、配置修订和表，文件仅含 32 位十六进制值，不保存凭据。美股两个分区共享代次并保持独立缓存指纹。读取始终先检查现有配置与授权，每次刷新前持久化单独加锁的 `pending-<随机串>`。普通完成或暂时失败时移除本次待定文件，明确拒绝时将它提升为新代次。未能提升或进程中断留下的未锁定待定文件阻止复用旧缓存，下一次在线刷新先处理待定代次。代次缺失、损坏或不可读时隐藏旧行。旧版无代次缓存需重新加载。

目录属于当前认证账号的`store.root/asset-directory/`，不进入研究会话、DSH历史或全局行情数据库。`index.json`仅保存固定股票身份／名称／简拼、来源、as_of／retrieved_at、限制、总数、loaded_at及配置授权指纹；不写秘密，最多20000条／8MiB。搜索结果最多50条不是目录容量上限，5577条目录及超过5000行快照仍完整保存和读取。24小时有效期仅适用于同账号且当前授权指纹一致的目录，失效时不能向新授权返回旧缓存。

目录读写沿账号根的目录描述符、NOFOLLOW、普通文件／大小校验和原子replace；只有`index.json`与固定`.pending.json`事务文件。pending使用O_EXCL创建，发布及清理前核验本次fd的device／inode；未知／遗留pending不删除，旧index可继续只读并显示刷新失败。来源读取或持久化失败不覆盖上一有效目录；缓存状态、目录后台task和真实SDK Future分开记录，批次间不能误报空闲。

按需load沿原`asset_observations`保存request中的section_sources／section_ranges、区块loaded_at及refresh_keys的键摘要／正文签名，未新增顶层Store键或数据库。相同来源和范围的普通区块15分钟内复用；显式来源变化保存到目标区块并重新查询，显式refresh绕过缓存。缓存、冻结历史和合并路径的成功受理也必须持久签名，同键换条件409。先保存再启动task，保存失败503，仅原位撤回本次目标block／request／key／状态字段，保持其他活动区块和共享字典身份；不把活跃查询的结果写入脱离Store的旧对象。

新load补齐industry／holder_details／events，真实结果仍写所属会话的不可变DataHub manifest／raw／rows；部分或失败更新保留旧dataset及失败码。规范history指针只通过原history-job的版本／代次发布，不用普通load覆盖。目录关闭等待、初始／refresh／load共用区块锁，以及resident活动witness不改业务数据归属；旧观察、报告和原始历史证据不重写。

无显式日期的新缺失activity／margin把上海时区、截至保存end_date或当日的60日区间写入section_ranges；之后沿已保存范围重试。events在封闭参数生成中按同样截止规则派生60日业务区间，不新增events的section_ranges入口。旧create／refresh已保存的日期语义和财务披露报告期保持，实际查询区间仍由DataHub manifest冻结。

可选MarketStore将原件、逐次事实修订、覆盖证明与冻结快照分开，scope包含服务器owner/许可/source/config摘要，dataset包含单位/复权/因子和指标合同。未知缺口不能用最大日期或空响应消除；历史可得时间缺失不能冒充PIT。导出包含版本/原件哈希，正式根和外盘迁移尚未启用，详见研究仓合同。


2026-10-22 MCP隔离：仅macOS固定离线Python在新增权限、policy/runtime/安装树/schema复审后条件开放；逐次重验并在受管Seatbelt内执行。Node/npm、其他平台、凭据环境、网络和子进程需求保持受限或失败关闭。解析前字节/连接时限与真实进程回收分别核验，回收未知保留准入栅栏；固定远程及非受管Native维持各自合同。具体包就绪不由Doctor入口存在推断。

2026-10-22 插件私有目录保存 owned ZIP、immutable versions、index/review/session pins、source审批投影和MCP activation事务；私有文件 nofollow/原子写入，摘要与精确权限绑定，不复制外部宿主credential。共享审批目录不含用户秘密；卸载只删除自有副本且阻止删除被会话引用版本。原业务Store/会话文件保留。见[插件合同](../../research-web-plugins.md)。

2026-10-22 v4仍使用原version4 journal和全账号index canonical SHA-256冻结/复核，不新增业务schema；固定旧5495与PR180产品`9b436613aad9136f4959c992c89dd72fc7354ed5`。旧v1/v2/v3、原始/因子/规范快照、账号/模型/凭据及controller/evidence保持。旧v3因默认键物化被门禁拒绝后已正式恢复5495/preserved=true；v4承接已合并启动修复，不清洗索引、不忽略键或改严格保全。现有图/HTML/PNG保持，v4最终资格和实际切换保全另证。

2026-10-22 Wind部署profile v3只在原v4 journal内记录封闭mode、旧5495与产品a0ff3ae2身份，不新增journal版本或业务schema。主实例与全部账号业务index顶层值仍冻结canonical SHA-256并区分缺失/空值，前进/回滚/恢复逐项复核；观察、历史块、规范快照、会话、报告、账号和凭据不覆盖。旧v1/v2恢复材料与controller/evidence保持，产品存储/交接图准确且本轮不改HTML/PNG。真实切换前后保全由root另留证，产品与profile候选验收分开。

## 资产历史与图表偏好存储

2026-10-23 新任务冻结requested source及source_configuration_digests真实来源映射；auto不对空配置构造摘要。旧job缺source只在读取时解释为tinysoft，不回填旧磁盘。非tinysoft近期原始日线使用`asset-history-raw-2`标记；输入保留实际provider、source_url、manifest/hash、来源配置指纹及声明单位，最终发布与缓存复用重验实际来源授权。旧`asset-history-1`及固定复权快照继续读取。没有上市日证据时listing_date为null、boundary_verified/full_history为false，1990扫描下界不能充当上市边界。

可选历史as_of只影响新任务冻结的截止及其独立规范版本；None保留旧任务／旧请求兼容。已有完整历史在报价交易日超过旧锚点时重建完整覆盖，不把原数据或研究引用改成近期两年；旧dataset、raw、因子及manifest仍可复核。新旧as_of版本各自保留定义／因子／范围证据，失败不得覆盖旧指针，服务恢复和缓存复用仍复核归属与授权。

最后核对：2026-10-22。Store在内存兼容提供`asset_history_jobs={}`、`asset_history_keys={}`及`chart_preferences={panels:[volume,macd],revision:0}`，无数据库/schema迁移。对于旧磁盘中未有且仍精确等于这些默认值（含JSON类型）的键，启动或无关服务save只序列化原有业务字段，不把三键物化到`index.json`；某键第一次真正改变后才写入，并在原子替换成功后登记为已持久化。原磁盘已存在的键，包括空对象、空列表或null，以及已持久化后恢复默认的键均不得删除；保存失败不提前登记。其他键、原子写入/错误处理及部署严格保全比对保持。指标偏好保留0至15个唯一有序副图及revision，默认VOL＋MACD，账号内所有证券共用；保存失败恢复原值。任务保存原始请求、观察/会话身份、代次、当前快照、扫描进度和安全失败码，公开投影隐藏内部字段。

该边界修复了旧24项业务键/12账号未变、却因启动新增3个默认键而被严格保全门拒绝的v3切换。故障回滚/恢复另留真实状态；不通过忽略新增键、清洗原索引、改控制器或伪造保全摘要解决。现有数据根、快照和交接图未变化，不重画图，也不改CI结构。

不可变块位于当前账号 `.control/asset-history/chunks/<UUID>.json`，绑定证券、会话、观察、扫描区间、配置摘要、定义哈希、原始来源manifest、规范原始行及逐日因子；重试复用前复验归属、哈希、授权和因子版本。单次取数沿原 `.control/snapshots/<session>/<dataset>/` 保存行、raw和manifest。每块校验后创建包含全部累计日线的新规范snapshot，`asset_history` metadata 同时保存固定截止/锚点、定义、因子版本/摘要、实际与扫描coverage及全部输入；随后核对generation、原dataset指针和授权再原子保存Store。存储失败恢复原内存指针，已发表旧快照继续可读，不把部分成功说成全历史完成。

前复权 `P(t)*A(t)/A(as_of)`，后复权 `P(t)*A(t)/A(listing_date)`；更早历史扩展保留既有截止锚点。同一规范快照的全行使用相同定义/因子版本，不能直接拼接不同锚点的复权块。原始行、因子和输入证据保留；缺失、冲突、未证明上市日/锚点或版本变化失败关闭，不补因子或回退原价。量额不随复权缩放，OHLC单位/币种未知保持未知。细则与有限厂商预检范围见[DataHub](../../research-web-datahub.md#资产历史任务与固定复权)。

旧观察、原DataHub快照及旧研究冻结材料不重写。交接复制规范行和自包含的raw/因子/metadata，来源hash仍可复核。会话purge先取消并等待真实Future排空；Store拒绝清理非终态任务，缓存逐项核验归属与哈希，未知对象保留并报错。进程恢复将无存活owner的任务标为interrupted，显式重试后才继续取数；服务关闭与会话取消共用排空边界。常驻活动投影和操作员空闲证明覆盖非终态任务及真实Future，不因浏览器关闭或HTTP取消而提前放行。

## 全市场概览缓存

2026-10-23仍使用当前/上一完整缓存：summary可选增加`previous_close`逐股昨日金额及来源/收盘见证，资金增加最多30日期的`history_rows`及原来源/采集时间；无业务index迁移、新数据库或跨账号共享。旧字段缺失兼容读取，见证不足不认证昨日数据。重复刷新保留已验证昨日基线；失败/取消/原子落盘异常保持原记录。沿原16MiB单记录/64MiB总容量，不扩大读取预算。

固定12指数完整Provider响应可由Host桥同步捕获到已配置/启用的个人研究仓，使用既有SnapshotSeries的单一响应封包/首次观测槽位和不可变原件，不新增schema。该内部仓库dataset不是研究会话物化dataset；保存的规范响应JSON不冒充HTTP wire字节。POST真实刷新、允许缓存的内部读、profile/source摘要重验和partial保护见[DataHub](../../research-web-datahub.md#无会话全市场数据)。原市场缓存格式/GET语义保持，新增warehouse元数据只说明实际仓库结果。

全市场缓存属于当前用户 `store.root/market-cache/`，与 `index.json`、研究 inputs/outputs 和会话数据集分离；保留当前及上一完整快照，有界原子写入，失败／partial 不覆盖可恢复的完整版本。GET 筛选、分页与 CSV 固定 snapshot_id，板块成员与同份股票池相交；筛选不改变总览分母。数据流见[市场概览](../../../outputs/research-web-architecture/13-market-overview.html)。

报价行保留来源上市日期 `listing_date`；summary 的 `upcoming_count` 区分目录内未来上市证券与一般缺报价。未来上市行不参与有效行情统计，原始缺口保留；`complete` 认证范围分页，不认证每个字段都有值。成交额缺口不补零，不将旧范围中的退市／非普通股复制到当前快照。

资产观察 v2 profile 在原 v4 journal 中记录固定 mode、旧版与目标，主实例及全部私有账号业务 index 仍按每个顶层值冻结 canonical SHA256，区分缺失与空值；v1 同样保留此检查。前进、回滚、完成和 preparing 恢复不覆盖观察、查询、会话、账号或凭据。固定身份增加不改变 journal 版本、数据根、HTTP 或业务存储，现有文件流图无需新增节点。

valuation／coverageRows为浏览器内存投影，不直接写入数据集或数据库。来源状态按当前封闭区块动态统计，已读取空结果、未hydrate、更新中旧快照及本次失败分别保留，不能只凭dataset标识宣称取得；新闻／公告独立。目录与load的新增持久字段和文件见本章开头，不沿用此前纯静态摘要迭代的固定八区计数。

资产图表沿原会话快照计算六MA／BOLL／MACD／KDJ／RSI及180桶前缀筹码，不写回来源。section_sources／section_ranges及本轮load签名、loaded_at随asset_observations保存，旧记录兼容。财务／股东／行业／事件缺字段保留未知；本轮移除宏观占位，资金净额和北向持仓不冒充流入／流出。来源、单位、币种、TTM／MRQ、复权及报告期各自保留。

CI大日志读取预算30→120秒仅改变资格证明的网络等待，不写DataHub、会话或业务索引。资产专项仍核对主实例及私有账号完整索引摘要，读取器完整SHA256绑定入原恢复包，不覆盖业务数据。

资产观察部署沿原v4 journal记录profile、固定旧版、目标及逐路径Git身份；旧记录仍由原model profile解释。资产/查询状态只读用于空闲证明，不恢复或重写观察数据；保全摘要、业务数据根和凭据存储保持。

资产观察继续保存于既有 Store 的 `asset_observations`，行情/财务等实际数据仍是所属研究会话的 DataHub 快照，没有新增数据库或迁移。单区块刷新在观察记录内保存 `refresh_keys` 的 SHA-256 键、目标区块及 `call_id`，公开响应隐藏原请求、刷新键和内部 sample，只给受限请求参数、区块状态与 dataset 标识。受理先持久化再创建取数任务，保存失败回退内存状态且不启动查询。

刷新保持原 dataset 直到新结果可用；失败、取消或重启中断保留原 dataset 身份，同时标明新的 `failure_code`，不得把旧快照冒充本次刷新成功。已有加载区块没有存活 owner 时恢复为 `unavailable/interrupted`，取消为 `unavailable/cancelled`；不自动重试厂商取数。财务最新一期、Wind资金／两融60天及旧观察行情按原参数记录；新历史任务按上述独立coverage保存；图表仅从这些快照行计算，Golddata 新闻/公告阅读不写成 DataHub 快照或 Hot 证据。

联合升级 journal 增加各发布角色的 common directory/inode 元数据；原 source_common、业务数据、凭据及会话不改写。冻结源码从权威源码仓库创建，发布 clone 原地保留。

PR168 导航资格只增加五个精确 UI blob 身份；v4 journal、原数据摘要和非秘密模型元数据格式不变。新旧会话、附件、原生历史、模型连接及凭据仍在原根，界面更新不移动或重新创建这些对象。

联合升级 v4 journal 保存旧源码/wheel、配置、非秘密模型元数据和完整保全摘要；独立内容寻址恢复包在停机前准备。只变更部署 revision/baseline 与网关匹配绑定，不覆盖业务文件、账号库、凭据或会话；到期删除历史可能被启动清理时先阻断。

恢复任务的工具PATH由plist身份摘要绑定；冻结包和plist均保留内容身份。环境修复不更改业务文件、会话、账号库或模型配置格式。

v3 journal记录static-gateway模式、实际primary、两份资格及三段blob；保全摘要与旧业务文件格式不变。恢复仅回退网关，账号库、会话和模型设置不覆盖。

显式静态准备只写私有 candidate/wheel 与 scope/blob 回执，不回写会话、附件、账号库或模型配置；旧 candidate 仅在已接受退休或同一审查身份时可处理。真实部署后的原文件/会话摘要及非秘密模型指纹继续独立核对。

新网页研究在既有receipt冻结report_binding_policy=bound-analysis-v1，不回写旧receipt。中文字数目标同时读取当前问题及原冻结requirements，补资料新回合不得丢失；目标冲突时拒绝，不选择较宽松值。report_plan保存system_plan与由系统生成的presentation；analysis只允许{{fact:同节已选引用}}和{{formula:$计算id}}插入数字，完整指标/期间/单位一同生成，不接受裸value替换。标题、缺口及建议也拒绝作者手写数字/算式。annual_change和gdp_implicit_deflator仅接收真实年度GDP原始观测，按精确输入计算，仍不认证统计可比性。重复英文取证句、逐项声明/笔记/精确轨迹保存为research-report-<随机id>-audit.json；canonical的audit_attachment绑定文件SHA，附件内绑定报告语义core SHA，最终归档再绑定完整canonical SHA及全部文件，避免循环哈希。附件与原生格式分开计数，随JSON最后发布及回滚；缺失/损坏附件属于完整性失败。约中文字数从冻结问题识别（允许的/正文表述），按可见标题/章节/去重数据表/缺口汉字数±20%核对，不把来源目录或审计底稿算入正文。

完整保全manifest可能超过1 MB。仅gateway-upgrade.json使用16 MB专属私有reader/writer，发送首个信号前按实际UTF-8编码预留4096字节phase余量。reader对同一fd核对uid/0600/nlink、前后身份/长度/时间和当前路径，拒绝替换、短读或超限；通用配置与业务数据格式不变。

进程映像修复只使既有升级journal的command记录已验证的实际argv0，journal/schema、账号库、模型设置及会话文件格式不变；内核探针不读取研究内容。

网关升级仅新增私有 run/gateway-upgrade.json、birth-fence.json 及结果/恢复证据。owner.json 空槽的操作员占位是带inode/事务标记的目录，不伪造原生owner记录；原子no-replace发布，退休阶段持久化后只清理本事务对象。账号库只持EX查询并rollback，研究文件与模型设置不改写。

启动清理失败的实例由原网关在内存中跟踪，不新增磁盘记录。原生进程认证失败诊断仅记录不匹配字段名和文件变化类别，不写入认证值、路径、进程号或文件标识。

研究版本列表包括当前检查归档和同任务旧稿，is_current/quality_binding 区分当前与未绑定检查；旧稿不能继承新版本 passed。SDK sources 有界覆盖最多20上传加20已取得网页；GDP 投影保留原文 span、全文 SHA、期间、单位及初步/最终版本。没有数据迁移或报告改写。

旧 payload 和 SDK 默认三格式保持兼容；允许网页取证的任务从首次空索引就统一 plan，独立 Python 仍用于计算/阅读/绘图。新增 calculations 只含id/operation/operands/decimal_places，sections以$计算id选择；数值、单位、引文、所有父来源、notes/coverage均由系统从实际观测构造。Host独立重读原始输入重算，派生scope绑定任务/配方/父观测，不能用模型副本或声明value认证。分析、缺口和跨版本可比性保留原检查。

research_report_delivery 为动态只读投影，不迁移存储：files 指向当前规范JSON及其Host检查归档，aliases仅包含实际字节哈希相同的本会话路径。64文件/32MB是可选别名扫描上限，超限只禁用未检查别名，不影响已验证归档；旧版本与原生消息不改写。

SDK 兼容读取不迁移数据：resources 中原 helper/字体保持原字节，新报告由当前 Host 包的固定 SDK 处理，所有输入、输出、谱系和模型设置仍归原会话。_SESSION_ROOT 只定位 PDF 输出/恢复 cwd，不是质量或路径授权。

Host 抓取的 inputs/web-*.txt 按本会话 web_evidence 的真实 file_id/path 登记保持 web 来源身份；文件和历史仍原位可读，不再在来源清单、业务索引/快照或上传观测中产生无日期的 file 别名。普通用户上传的同前缀文件不凭名称排除。登记与 Store 路径不一致时拒绝分类，不回退为上传。

resources/research_report_plan.py 在原沙箱组装 JSON、Markdown及冻结要求中的HTML/Word/PDF；仅显式summary生成工作簿。只/仅生成的明确格式列表从冻结question推导，由受信上下文传入，Host独立核对；模型不能通过report_formats删减必需交付。原默认仍为三格式。数值表格只投影正文内一致声明，全文与缺口仍完整保留。calculations以精确有理数执行有界计算并只在最终展示时一次HALF_UP舍入，保留精确分数和操作数/公式trace；展示值由Host独立重算认证，绝不修改原质量门。旧Summary的ExactValues/Calc、真实父来源及建议不自动认证合同保持。所选格式先暂存、归档旧版，再最后发布JSON；回滚先撤下新JSON，全部恢复后最后恢复旧JSON，恢复失败保留私有恢复副本并保持canonical缺失。

比较case的数据和产物不进入生产会话。只克隆实际取得的响应作审计，不回填模型证据；预览/下载和归档分别核对实际字节。缺原生格式、版本或质量回执保留缺项，辅助审计文件不冒充原生交付。

web_search 原生 Markdown Sources 清单与旧 JSON 均可登记，身份保持原始 title/url（含片段），state=search_summary 不含正文。Host 只按已登记 ID 读取公开 HTTPS，正文 inputs/web-<id>.txt 与会话 web_evidence 记录实际字节 SHA、最终URL和取得时间；模型不能写 inputs 或自报观测。质量检查重读并复验这些字节。

每次检查把规范 outputs/research-report.json 的内容哈希与经核验的 JSON/HTML/DOCX/PDF 归档关联到具体检查 ID。同回合新版替换会产生新哈希和回执，旧版保持旧状态；历史 fallback 没有相符内容哈希时保持 incomplete，不借用最新报告的 passed。当前版不重复显示为历史，旁路 JSON 不成为规范报告。

write_summary_workbook原子生成Summary的metric/value数值首表、完整空白分隔行及独立ExactValues；额外Facts/Notes等表不混入首表，列表单元格保存JSON且转义公式文本。CPI历史月值仅来自核对过的表头/同一行，百分点按Decimal复算；前月同比只接受完整肯定发布段落并核对本期表格。NIST仅提取原字节句，不认证译文/落地。

可选calculations是数据配方，不是脚本或可信结果；Host只读取本会话允许inputs的实际全文字节并核对SHA，生成绑定用户根/session/task/算法/输入与配方摘要的观测。模型sources/coverage/notes仍由原门逐项核验，不自动改写。

幂等请求头透传不改变账号库、会话及模型配置格式，不搬移历史或凭据；原后端继续维护请求幂等性。

stage 释放仅归档原私有身份账本并退休容量；全部数据、日志、缓存、凭据和模型密钥卷以及恢复档保持原样，不迁移或删除。

常驻私有resident.json增加可选整数max_additional_instances（1至4），缺失保留额外1；不改变SQLite、会话、文件、模型及控制token格式。容量修改与版本路径一起通过已审操作事务保全、回滚及重启，不迁移用户数据。

不新增端口账本或schema：用户.control/datahub.json及可选mcp-runtime.json继续是可信回调地址权威；恢复只读其原址，不重写token。原址事务journal存在时不启动用户pair。

primary UI 文件只从已验证的旧 project/app/research_web/ui 读取；数据与源码根均不能由浏览器传入。静态响应不缓存，原研究文件与模型命名空间不搬移。

显式附接不搬移原 `research-web`：primary 继续使用原 index、会话文件和模型凭据命名空间。私有 server/resident.json 记录非秘密绑定与源码 SHA；run/cutover.json 是切换写入栅栏，run/recovery 保存前一 boot 的控制记录。保全摘要覆盖全部原会话文件（包括业务 tmp 和 .lock），只记录内容哈希与计数；原模型密钥值不读取。账号库和生产验收证据不进入 Git。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](../../research-web-ai-news.md)。

## 服务器账号与用户数据

可选服务器根默认为 `~/.research-workbench/server/`，与原 `research-web/` 个人数据根分离。`accounts.sqlite3` 只保存账号、scrypt 密码摘要、登录令牌哈希、过期与限速事实；不保存研究正文。服务端生成的 UUID 对应 `users/{uuid}/research-web/`，其 Store 索引、`sessions/{session_id}/inputs|outputs` 和 `runtime/home/sessions/` DSH 历史各自独立；`users/{uuid}/state/` 保存该实例私有认证及所有权记录。`logs/server.jsonl`、`logs/runtime.jsonl` 记录非秘密审计；用户 pair 日志在其数据根 `logs/`。

全局资讯单独使用 `server_root/shared/ai-news` 的原API/worker配置、私有token与独立PostgreSQL；不存入任何用户Store、DSH HOME或个人凭据命名空间。成员共享公开阅读投影，管理和状态仅admin；tenant后端无法代理全局AI路径。默认bridge不创建该目录，备份账号或用户研究根不能替代独立资讯库的备份与恢复核验。

服务器目录权限为 0700、私有文件 0600，拒绝符号链接、硬链接及未知归属；凭据继续按用户 data home 命名空间进入既有系统凭据设施，不复制管理员密钥。账号密码重置或停用撤销所有登录态，停用账号不删除其历史和文件。只备份账号 SQLite 不能恢复聊天：完整服务备份须包括所有用户数据、DSH 历史及经独立授权的凭据恢复方案。首版不自动迁移原个人数据或清理用户历史；同 UID 后端本身仍受信任，文件目录分离不是 OS 隔离。

报告 Workflow 在新建租户的服务器 profile 禁用；附接原Native Host的主管理员仅按显式周报合同开放，不能把该例外授予其他管理员。FinGPT/Claw 的原会话文件和文件式文档继续按用户根校验。浏览器草稿用账号 UUID 命名空间的 sessionStorage，导航偏好用相同账号空间的 localStorage，避免恢复其他账号状态；Cookie 不进入这些存储。同一浏览器 profile 的本地存储仍由该 profile 持有，命名空间不是本地数据保密边界；浏览器下载副本由用户自行保管。

## FinGPT 证据与报告版本

每轮用户要求、截止时点、模式、前轮身份及质量回执复用 Host receipt；DSH 继续保存原生正文。模型只能提出报告、覆盖定位和数值主张，不能修改冻结要求或自证通过。Host 有界读取文本附件及 DataHub 快照真实字节，将数值、期间、单位绑定后复算；无法确定的结论保留未核验。

新报告替换前将上一版 JSON/HTML/DOCX/PDF 的可用字节归档至会话 outputs/report-versions，原本缺失的产物继续标缺失，Host 保存哈希锚点。当前报告完整性无效时停止报告导出，原始输入附件保留可读。历史版本按原检查结果展示；版本保留不等于恢复执行，续研仍为新的原生回合。

原生沙箱内的归档临时目录以 UUID 名称在同一输出目录排他创建，不调用会解析相对路径并访问 getcwd 的 tempfile.mkdtemp。字节复验、只读归档、原子发布与错误清理保持；沙箱权限不扩大。当前质量投影只接收会话文件映射中的 outputs/research-report.json；同名备份不覆盖当前报告，只有非规范副本或重复规范身份时仍判 invalid。

Host专项升级只读检查index中sessions/项目/导航命名空间类型，不迁移或回写数据；原Claw项目和凭据保留。成功健康后baseline审核位于私有resident/baseline-reviews/<target>.json并原子更新config.baseline，固定controller artifact、工具路径、生产目录及端口不变；候选/accepted/transaction仍由原事务维护，回滚不覆盖研究数据。

旧格式历史保持原始字节和文件时间，不发布迁移 successor。搜索只删除陈旧派生索引，不修改用户原文或文件产物；未搜索会话数量和片段只在当前搜索响应中返回。

resident管理记录位于产品home/resident，config/state/candidate/transaction/accepted及失败SHA隔离
均为用户私有JSON；artifact与wheel记录hash/来源SHA。journal先于停服务同步文件及目录。
回滚只恢复源码、wheel和安装manifest，不还原PID/auth、不覆盖研究data或Keychain；敏感持久化变化暂停。

Claw 步骤展开显示实际参数、结果、错误、已知退出码与耗时；回答可折叠回执不改变文件身份、哈希或来源。聊天试跑继续用独立执行会话及Run定义快照；执行结束、文件实际交付和金融数据缺口分别核验，纯执行流文件不得冒充真实收盘研究。

任务资源ledger与回执位于Git common directory的`leon-engineering/resource-closeout/<task-id>/`；日志证据逐文件hash复核后保存到其私有evidence目录。node_modules、.venv等可再生依赖不进入永久证据；业务数据、凭据及恢复归档均保留。卷清理继续使用原docker_resources的归档、SHA和真实恢复比较。宿主df增量与缓存逻辑容量分开记录，不重复累计共享层。

Hot Word投影与既有report_documents共用标准日志，导入不初始化旧core.settings或读取
开发.env，不创建项目根的旧存储目录。单次报告在Docker只读根内仅用内存生成，原件
由Hot持久表保存；Host明确保留副本时仍只写其受控私有资料根。

AKShare不支持的northbound/money_flow资金口径及index/ETF股票feed快照在选择、缓存和SDK前
失败关闭，不把个股资金流或股票价格冒充目标数据。fund_flow按日期裁剪再限行数，股票后缀保持。
Provider semantics revision纳入非秘密授权摘要；旧cache不能复用，新调用可重新取数，历史raw/rows保留。
Matplotlib字体使用research_helpers.chinese_font_path()的打包绝对路径；旧会话可由该模块__file__
构造同一已准入字体路径，不需要getcwd、额外宿主目录或网络权限。

`external_data` 复用既有 Broker、会话快照和原生工具桥，不创建新数据执行器。
外部来源总目录包含取数登记与仅参考来源；目录、凭据配置、健康和实际查询状态分别认证。
外部响应保存供应商原字段及单次响应限制；未验证成交量单位保持 provider_defined，
指数价格使用 points，不猜测换算。模型面对的前三行样例按 UTF-8 字节裁剪，完整数据仍在
会话 inputs/datasets 的 JSON/CSV 中；不能用截断样例认证历史完整性。

services/hot/evaluation/real-corpus-v1.json为可版本化公开样本，保留不可变材料版本/原页/完整材料快照hash和三份模型packet/response hash。不是生产数据备份或秘密载体；外部参考文章未冒充已入PG。2开发/3回顾留出仅主样本分离，真实候选上下文重叠原样保留并在回执列出。

事件快照occurredAt/effectiveAt支持null、YYYY-MM-DD日精度和UTC毫秒时刻，新增可选dateEvidence两项nullable引用与manual.times；仍append-only/schema20，旧snapshot兼容。日期依据为材料id/revision/quote与来源时区，不能用取得时间补空。旧截止/旧简报/研究快照不回填，新冻结版本携带日期依据。

schema20原raw_pages metadata保存runId/pageIndex/url/stop/backfillDays，已有partial/gap枚举记录边界。每轮原件和inbox同事务先于水位；晚页失败仍保留早页但不发布成功水位，已存页解析不清除错误或回退水位。

sources只读返回adapter/catalog_id、绑定状态与激活许可，不回传完整config或秘密。来源表单期望版本来自最新config_revision，保存与审计沿原表；频率0由Host转为默认null，不增加数据文件或复制旧原文。

公开目录激活用JSONB合并只更新adapter/catalogId，旧配置额外字段和大整数原样保留；materials/material_versions/raw_pages及研究快照不改。审计追加理由、旧adapter和前后配置SHA，编码postgres-jsonb-text-v1对应实际SQL config::text，不把原配置或秘密复制到回执。

Hot周期aliases在旧Automation关闭时继续仅访问Hot PG和其已冻结简报，旧Automation Store没有读取或写入。已有计划/运行/选材不复制到旧调度存储；无新增schema、秘密或目录。

显式stage升级只更新固定image/source SHA及清空原容器projection，previous_image与data/logs/credentials/cache/model_key五卷保持。停止pre-AES兼容判断不读取密钥，不更改model_instance/model_store_state，不迁移业务数据。

可选`model.materialIds`只限定处理范围，不复制材料、事件或预算。明确选择的排队任务在同一hot.process队列按当前owner generation精确优先级领取；重启只取消/重新入队这些已选择的created/retry任务，不改其他任务ID/排队状态或活动尝试。schema20联合恢复已核验58表全量清单及所选真实研究报告字节哈希；恢复目标暂停，原生执行历史不恢复。

schema19保存follows、不可变follow_versions和follow_requests（理由/操作者/前后状态）。schema20保存periodic_plans、不可变计划版本/请求、periodic_runs和不可变选材。简报及周期run回执同事务发布；迟到领取回滚整个发布。每份周期简报包含planId/planVersion/runId、固定cutoff、窗口、跳过周期数、来源覆盖限制；网页/Markdown/DOCX沿同一冻结版本。关注中的旧事件ID沿既有别名解析，不复制事件或原件。

研究页面从不可变简报的报告集合中选择1–20个唯一材料ID，连同简报ID/版本准备已有Hot运行。原件及会话快照由既有Host校验发布；浏览器不复制可变原件。未知执行保留runId、问题、格式，核对不生成新runId或改变原deliveryKey。

Hot正式研究固定deliveryKey绑定问题和输出格式，并复验会话快照/manifest哈希。
只对数据库证明reserved、dispatched_at为空且无回执的尝试允许停止后显式取消/归还预留；
dispatching/outcome_unknown费用保留，操作审计和UUID重放避免重复退款。

Hot流回执复用原PG model_receipts；Host只透传绑定根Hot会话的预算操作，费用由Hot计算。
hot-context内容不授予权限。请求含完整messages/tools/toolHistory，以UTF8字节加余量登记；
未知结果保留额度，未保存回执不输出。

AIHOT阅读界面适配只读取原事件、频道和材料投影；列表日期明确是观察日期，展示层不重写
原文/版本/发布时间、不搬运Golddata记录进Hot。新版快捷筛选开始时清空旧分页与cutoff，
失败后不能用新条件续接旧频道资料；本页热度不是完整来源覆盖或全榜。

schema17 在同一 Hot PG 增加不可变 research_model_calls，关联现有 model_attempts、
研究 run/session、请求哈希和固定价目；与预算预留原子提交。它不保存凭据，也不新建
快照目录或付费队列。归档现有全 schema 清单会包含该表，研究文件联合恢复仍待验。

私有research.model接口复用该call映射及同一model账本。完整流回执最多1MiB/8192块；
服务按固定价目和标准usage计算费用，不接收调用方费用。已知失败保留rejected缓存标记；
缺usage或结束标记不能冒充完成。完整回执的签名帧及缓存返回最多2MiB，普通帧范围不变。

Hot 非秘密配置位于产品数据根的 `hot/settings.json`，采用 0600 原子替换并绑定当前项目根；
未启动时诊断不创建目录或查询凭据；实时状态通过系统库解析签名 key。`identity.json` 与
`process.json` 绑定项目与进程身份；受管 PG 使用独立实例卷和私有密码文件导出，秘密权威仍为系统库。
Hot 业务材料、版本和任务由独立 PostgreSQL schema 持有，不让
后台进程写现有 Store。研究快照联合恢复尚未实现；当前最小库恢复不能证明会话恢复。
Hot 私有归档包含 `hot.dump` 和认证清单，原文 bytea 随库保存；`archive-attempt.json`
记录非秘密执行状态，未知结果阻止自动重复恢复。当前归档上限为 256 MiB。
`collection_runs` 关联准确领取尝试；`material_inbox` 保存不可变解析输入及单向处理标记。
原文、全页 inbox、水位和 parse 入队原子提交；解析批次共享原文 ID，材料版本不会覆盖。
来源为最新快照，不能推断历史完整覆盖；无效编码或 XML 保留原文与错误，成功水位不前移。
`source_control_requests` 保存不可变前后状态、请求 hash、操作者类别、时间与代次；
来源 `config_revision` 条件更新避免并发覆盖，`frequency_seconds` 可空以继承全局周期。
同内容重复条目的原始时间可能保存为排序 JSON 数组字符串；可信瞬时冲突时 parsed time 为 null，
完整原文和页 metadata/gap 保留声明。材料身份不会因来源列举重复而增加，也不猜测发布时间。
Hot model_budgets 保存累计授权与收费预留，model_attempts 保存发送状态和令牌 hash；
model_receipts/model_results 不可变并按输入/模型参数 hash 复用。未知发送不退款，
迟到回执可保留，但不能绕过业务任务的代次/租约提交门。
固定 DSH 成功流不提供 HTTP request ID，provider_request_id 可为 NULL；不能伪造本地 UUID。
记录请求模型名与报价 hash，不把旧模型别名冒充为已验证后端版本或账单费用。
day_key 属于发送/预留所在日，派发跨日必须重验；未知尝试继续占额。cost_basis 明确计费来源。
频道条件配置保存在 channel_versions 与 channel_control_requests，纠错保存在 event_versions/
event_corrections；CLI不写旧Store或改动原文。配置/纠错输入为有界、无alias的JSON普通文件，
不接收凭据字段。频道集合可按ID选择；控制结果未知时，调用方须保存UUID和原参数用于重放。
Web输入为有界JSON正文而非本机路径；配置只在当前项目绑定的数据根保存。浏览器只保留
非秘密视图、已选材料ID和待确认控制参数，不复制原文或凭据，也不把Hot数据写回旧Store。
验收控制身份位于私有 hot/acceptance/model-identity.json，控制/worker 秘密只存系统凭据库。
真实模型回执与缓存留在持久 hot_acceptance_model schema，不能因重跑验收丢弃账本。
Hot内部简报冻结核心在同一只读repeatable-read事务中取得截止时点的频道配置、事件和
全部关联材料版本，保存原判断覆盖依据并生成有界、规范JSON哈希。Markdown区分归组摘要、
来源陈述与规则/模型/人工判断；不把旧判断覆盖写成当前采集健康。当前仅内部返回与验收导出，
尚无简报表、公开路由、DOCX或研究冻结原文副本，不能据此认证阶段四完成。

验收 control/ledger 位于实例私有 live-acceptance/<身份> 叶中，控制摘要、永久锁、FD 复核、原子替换和读回绑定票据。describe/reserve 不创建；init 拒绝已有或中断初始化的实例，不修复、不退款或重置。最多3票、512输出/票、1536累计；旧费用政策仅为已过期历史字段。

原生事件仍由 DSH 日志保存；历史/分页/SSE 归并的同序号冲突标记只保留在 Host 内存记录外层，不新增正文库、持久 schema 或写回日志。Automation 草稿及文件交付不能从计划项完成推导。

Docker 模型密文是 AES-256-GCM 版本化 envelope，复用私有文件权限、锁和原子替换。
credentials 卷的 models 子目录与独立只读 model_key 卷、随机实例身份共同构成恢复材料。
每次写入生成 nonce，AAD 绑定实例与 ref；身份/主密钥丢失或错误不会自动重建。
Host 认证 record 和通用业务凭据仍为独立通道，不接收模型 Key。

## ETF 工程模拟与真实准入边界

`portfolio_decisions/` 是 Host 内的确定性领域计算，独立于 framework-explain/verify 的只读解释。
固定 63 交易日总回报排序、正动量过滤、最多 3 个 ETF、周内最后交易日收盘后确认，最早下一时段模拟。
用户明确风险预算、证券/行业上限、现金下限、费用、滑点、价格偏离、参与率与有效期；示例只用于工程断言。

工程输入 `ReplayRequest` 包含不可变 `StrategySpec`、冻结 `ResearchSnapshot`、日期范围与人工裁决。
快照声明来源/版本、证券身份、历史资格、日历和可知时间、逐日未复权二级市场价格、总回报指数、
成交量份额单位、停牌/涨跌停、现金分配与拆合份额。NAV价格口径、单位错配、重复记录、非有限数值、
无时区时间与缺行业上限均拒绝。信号只读确认时刻可知的64个相邻交易日；缺历史阻断而不推导清仓。

`PaperEngine.step` 共供回放与前向工程模拟。等权后施加预算、证券、行业及现金约束，余量留现金，
不重新归一化。成交再按可用现金、价格和现有敞口检查。旧可卖批次与当日新买批次分开；
未成交卖单不释放资金。数量/价格按显式版本单位取整；涨跌停触价保守拒绝。部分成交、延期、过期、
撤销分别保存。整数份额公司行动与现金分配只按显式数据入账；分数份额权益未支持，拒绝执行。
公司行动导致原计划失效时撤销并等待新计划。

关联链为 strategy version → signal → intent/decision → order → fill → lots/cash/review。
人工采纳、否决、延期仅接受相应周频事件到下一交易时段前的窗口，保存理由、证据与前状态，
机械影子结果另算。checkpoint绑定全部输入，重复日无效，异常整日回滚。
开盘字段与公司行动由独立 `execution_known_at` 绑定，必须在09:30可知；close/总回报按 `known_at`
用于收盘信号。成交风险估值只用开盘价，扣费/滑点后重检全账户。全日成交量明确作为
`daily_post_session_participation` 的事后撮合上限，成交分别记录假定开盘时间与盘后确认时间，
不把全日成交量声称为开盘已知。持仓公司行动资料晚到时回滚该日、停止推进、保留账本缺口，
当前请求区间收益显示未知；恢复不能跳过尚未处理的交易日。
SQLite位于产品根 `portfolio-decisions/paper.sqlite3`；完整请求、结果、版本与幂等键同一事务提交。
完整输入和实现摘要共同生成运行ID；键重用但输入变化返回冲突，策略版本不可改写。输入/单个结果各≤8MiB，
运行ID及checkpoint另绑定规则实现源码摘要，避免不同实现复用同一结果；该摘要不是准入回执。
资产≤30、日历≤1500、运行≤100；列表只读摘要。沿已有产品隔离，无全局数据库前置。

真实入口始终 `BLOCKED`：DataHub尚无已认证的ETF历史资格、二级市场原价、总回报、公司行动与
可知时间闭包，必要计算能力真实当前版本比较证据未闭合。`provenance=engineering_only`上传不授予准入，
不能通过别名、复制旧calculator或普通JSON绕过receipt-gated Skills。readiness只读现有DataHub目录，
不自动取数。工程API不注册为DSH Tool/Automation，不接券商或真实成交；真实适配及准入须独立验证。

复盘保存净/毛收益、费用、回撤、换手、现金、基准、未成交与估值缺口。缺估值不输出完整净值或收益；
参数试验随规则保存，未认证真实固定样本/样本外区间时研究状态为`NOT_VALIDATED`。
毛收益只加入已支付费用，不代表另一成交路径的反事实回测。

会话文件的 Markdown 预览响应使用 `text/plain`，让浏览器在既有 sandbox iframe 内显示原始内容；下载仍按原始 Markdown 类型和字节返回。此处不执行Markdown中的HTML，不改变归属校验、CSP或下载路径；格式化报告仍由安全Markdown渲染器展示。

`write_deliverables(..., formats=['md'])` 只生成所选格式，按需导入 Office/PDF 依赖；默认调用继续生成原四格式，旧 pdf=True 继续兼容。空、非法或矛盾选择在创建目录前拒绝并记录日志，Path 返回值保持兼容；对话工具打印路径时先转为字符串。原对话可在禁脚本的沙箱 iframe 内展开同一 Run 执行会话的真实 MD 预览，不复制到来源会话输入，也不授权模型跨会话引用。

Claw 原对话运行卡显示真实执行会话的文件和版本来源，不复制或合并其他会话产物。执行要求由历史 Run 快照恢复，正文完成不替代文件校验；DataHub 查询身份、实际日期、单位及覆盖口径保留在模型摘要，不把单一未识别标的当作指数或全市场。

历史子 Agent 的原生 catalog 与正文保持原状。模型设置可以读取已核实的 inactive 活动而不恢复 unknown 执行模式；不清理、转换或重写历史记录，也不改产品索引 schema。

## Claw 本地研究项目

`claw_projects.py` 按 mode 管理索引中的 `claw_projects`（原键保留）与新增 `fingpt_projects`，及所属模式会话的 `project_id`；旧会话归入各模式默认项目，不迁移历史数据，执行 `workspace_id=research` 不变，项目归档不删除会话或文件。成员聚合、移组、会话创建及显式文件引用均验证同模式项目归属。

`navigation.py` 在同一 Store 的新增 `session_navigation` 键下按 claw/fingpt 保存 `{revision,pinned,project_order}`，缺省 revision=0、列表为空。导航只是元数据，不复制正文、产物或研究事实。写入沿 ResearchService.lock 和 Store.save 的原子替换，并在失败时恢复旧内存对象；冲突拒绝且不覆盖原状态。读取过滤已删除会话、归档项目及其会话的失效导航引用，不清理源记录、不写索引。项目排序可为有效 ID 子集，新项目由客户端追加；两模式的默认项目 ID 均为 default，但对应独立成员及导航。
项目文件列表保留来源会话和 SHA-256；跨会话文件引用须显式选择，同项目归属、普通文件身份、允许附件格式与 30 MiB 上限逐项校验，读取源文件使用既有 descriptor-relative `Store.open_file`。
复制生成独立附件，并在 `file_references` 保存来源与内容哈希；来源后续修改不改变已经引用的副本。附件索引与来源记录通过一次 Store.save 发布，避免扫描附件时提前保存；包含临时索引创建失败在内的 OSError 会恢复旧索引/来源记录，并移除本次新副本，既有附件保持原样。项目保存与移组也在裸 OSError 时恢复原内存状态并返回领域错误。
DataHub 资料快照仍属于原会话，项目仅聚合摘要和来源链接，不隐式复制或混入新会话数据准入范围。

项目计数、会话标题、资料摘要与文件列表均以当前可读成员为准。引用前重新检查来源和目标，聚合与转引副本时逐层检查原会话的可读性、模式、项目和文件登记。来源移组、失去授权或引用成环时隐藏该项并拒绝转引。原副本保留，存储服务故障继续上报。

`automation_drafts` 保存提出、取消与确认状态；原生工具只提出草稿，不写可执行 `automations`。
确认调用原 Automation 创建逻辑，稳定创建键与内容绑定处理重复请求及确认检查点失败。旧目标保持默认停用；research_task 明确确认创建并启用，失败保留已创建停用任务。
任务保留 definition_version/definition_revisions，Run 保留 definition_snapshot/version 和 source_session_id。automation_tombstones 仅保存已删除稳定 ID 的拒绝重放索引；automation_trial_requests 保存用户请求序号到 Run 的受理指针，不保存第二份正文。历史研究与数据不迁移。执行会话删除或单条历史异常只显示受限结果，不阻断来源对话。

## 会话研究底稿与中文 PDF

research_sources 从本会话输入文件、DataHub 快照和已完成检索活动派生；web:URL摘要、file:文件ID、dataset:资料ID 是来源标识，不代表全文已读。网页日期未知、资料不完整或无法证实的引用保持限制。它不是第二套事实数据库。

受控 resources/research_report.py 的 write_research_report(output,payload) 共用同一正文生成 HTML/DOCX/PDF，重开后发布 outputs/research-report.json。底稿绑定 delivery.task_id，含 title/as_of/sections/required_sections/sources/notes/missing；section.id 与 note.stage_id 为显式底稿关联。每次生成使用独立文件名，并记录 artifact 名称与 SHA-256；变更/缺失或跨会话来源不认证质量检查。

PDF 使用锁定 ReportLab 与随包中文字体 Noto Sans SC（许可证与固定来源摘要在 resources/fonts）；所有文本转义，无外部字体或宿主 Office。PDF 交付检查在既有严格沙箱内重开，要求有文本且不超过 300 页，仍受 16 MiB 限额。源身份/声明覆盖检查不等价完整研究或数值事实复核。


新 Docker 目标采用每实例独立 data/logs/credentials/cache 四个命名卷；data 映射
`/data/research-web`，包含既有 DSH home、会话索引、上传、产物与产品日志。
管理账本保留数据卷身份；开发重建/退休仅删除精确所属容器，保留四卷与源码，
不迁移 canonical Native 根、PID、cookie、Keychain或旧Compose bind数据。
stage/prod不挂载开发源码，各实例网络、端口与运行状态分离。
通用业务凭据目录与模型存储仍是两个合同：Docker 模型桥显式绑定
`/run/rwb-secrets/private/models` 的加密记录，既有通用凭据保持原路径和格式。
主密钥一次创建且跨重启保留，两个 ref 的密文绑定 data-home 命名空间与账户；
缺失/损坏密钥或密文失败关闭，不从环境、旧 YAML 或 Native Keychain 恢复。

Docker 资源清理不删除产品 bind mount 的宿主目录。废弃数据卷先保存到本机私有归档目录，
以 SHA-256 和临时卷实际恢复/逐文件比较建立恢复证据，再删除原卷；归档不自动过期删除。
当前及上一接受镜像分别由原安装摘要和 `install/docker-previous-manifest.json` 保护，
失败发布恢复两份摘要。历史标签、未知卷与缓存不能被当作有效安装或可丢弃数据的证明。

DSH 0.2.1 的 preset 注册改为 owned overlay 中的声明式插件行；原 `.agent-presets/<id>/agent.cordis.yml` 仍是产品生成源，不再依赖旧版文件目录自动发现。空实例默认模型为 `deepseek-flash`；已有保存的模型 ID、历史会话和快照不自动重写。安装清单绑定新的固定源码及实际构建闭包，模型秘密仅进入 Native Keychain 或显式 Docker 加密凭据挂载，不随 preset、安装摘要或快照复制。

Automation 沿用 automation_runs 的 session_id、report_run_id、updated_at 和 failure_code 字段，不新增索引或迁移。已知关联通过现有原子 Store.save 写入；失败回滚内存关联，不以未落盘引用继续提交。报告晚到的会话 ID 同样保存；未知、陈旧和异目标引用保留失败原因与原记录，恢复不删除或重建原数据/产物。

Native 停止端口等待只在 RAM 保留停止前端口元组与最多45秒单调期限；
不保存观察基线或新状态，超时不写模式记录，产品数据、认证与凭据沿原路径。

模式切换 finalize 诊断仅使用既有 stderr logger，不创建报告快照、marker、持久 proof 或日志目录。
Native status 阶段诊断同样仅写固定 stderr 字段，不保存子进程报告或新增状态文件。

容器 Web 单轮就绪预算调整只影响现有内存中的探测期限；不新增持久字段、目录、
认证预写或数据迁移。失败仍清理本次精确子进程，研究数据与凭据保留原有路径。

异根 Native 认证只读取两份既有私有 launch ledger；调用内比较 hint、目录/record FD 和
进程事实均只在 RAM。不会新增 marker、持久 proof、Native 端点或认证文件，不读取环境/秘密，
研究会话、附件、控制 token/有效额外字段与凭据仍沿原路径；作用域退出关闭 FD 并清观察。

同 scope 的 Native own state 从原 mkstemp writer FD 保留 dup 到发布/就绪/停止结束，
只在 RAM 记录实际 Popen、记录元数据与完整进程/listener 基线。记录同内容替换不能继承
该观察；失败按精确 child 收尾，未知持久记录保留，不新增 auth、marker 或 proof 文件。

内部类型说明和格式整理不新增文件格式或持久字段；控制记录仍保留原 token/额外字段，
私有诊断仍不写入异常正文。类型检查日志与产品数据分开，不能充当运行时归属证明。

Docker missing/new-root witness 仅为调用内 RAM：保留真实 lease/controller、私有父/根 FD、inode/owner/mode 与已有 OS 监听身份，不写 marker、PID、认证、controls 或元数据备份。no-start 只发布原安装摘要与模式，产品根保持缺失；实际 start 创建私有根并在 up 前失去分配权限。失败后只按原精确容器归属清理本次对象，未知替换保留；根和用户数据不删除，不把已创建根清掉来假造下一次 fresh。旧状态、凭据与研究数据不迁移。

模型默认值、清除/回执未知标记及最近显式生成结果只保存于既有非秘密产品索引，不保存Key。macOS Native固定DSH模型秘密仅在系统Keychain；权限受限私有文件仅用于Host认证record；不进入DataHub快照、Automation索引、模型上下文或导出。提交前的未知标记支持取消/崩溃后的冷恢复失败关闭。

运行状态 guard 的拒绝取证仅进入既有私有日志：固定枚举与身份变化字段名不包含路径、
数值身份、文件内容、Cookie或token。不新增状态文件、marker、认证预写或数据迁移。
身份变化日志只增加精确root/runtime对方向与相对位置枚举；仍不记录具体祖先目录或真实UID/GID。

Docker `/state/runtime` 位于 1 MiB 的私有 `/state` tmpfs；认证通过每次启动/重启的原链重建，
容器停止丢弃状态，不做文件预写、marker、权限修复或旧认证迁移。
宿主 state/logs 单独 bind `/state/logs`，产品日志继续保存在 data-root/logs；
旧 host state/runtime 原样保留，数据与凭据持续使用原绑定。Docker VM tmpfs 可能进入 swap，
见 [Docker 文档](https://docs.docker.com/engine/storage/tmpfs/)，不能宣称秘密永不落盘。

包明确发布子树中的 `doc/docs` 代码和配套运行资源属于镜像资产，继续进入既有 staged manifest。
用户资料与包顶层文档不因此进入运行资产；未选开发包、测试、fixture、缓存不复制。

Docker 派生资产的根模块相对别名只指向镜像内已选生产包，和私有 pnpm hoist 一同进入已有
staged manifest。它们属于只读代码资产，不迁移用户 Profile、日志、缓存或研究资料。

构建stream复用调用方私有任务stdout日志；仅脱敏内容外流，不新增持久数据格式或研究文件。原始捕获每路≤2MiB、合计≤4MiB，不上传日志。

Docker builder 的 Node headers 是固定基础镜像资产，和 binary 同源，不是用户数据或新依赖锁。
完整目录覆盖 config.gypi/common.gypi；只在 dsh-builder 使用，不进入最终 runtime 或研究根。

Docker pnpm 下载并发 8、单请求期限 120 秒是[构建命令局部参数](../../research-web-installation.md)，
不新增缓存或持久字段，也不改变研究数据、认证状态或凭据路径。

Docker CLI代理只来自本次host环境校验，不写研究数据、manifest、Compose或镜像；provider
秘密和Docker endpoint/TLS覆盖项不继承。Doctor.proxy只投影state/configured/local_bypass/issues，
没有代理URL、认证或NO_PROXY原列表。

正常 Native installer auto-start 凭同次 manager 在真实持锁 scope 实际创建根并保留身份至
build-lock 就绪，不能从已有文件认领；no-start/跨调用没有该证明。环境 marker 仅证明
checkout-owned Python，不承载数据根 witness、lease 或控制 token。

Native 补齐任一缺失控制文件前先只读验证全部既有控制记录；MCP-only 动态 origin 成为
正常 DataHub creator 的输入，畸形 MCP 不会留下新建 DataHub 文件。

Native 环境和运行账本缺失的只读桥核验监听事实，不创建账本或控制文件；外来实例的
已证明监听不会被当作本研究数据根的写者，未知或同根进程仍保留原文件并拒绝生命周期。

Web 的 RESEARCH_DATA_HOME 与 DSH 配置均可使其他 checkout 使用相同数据根；仅 argv 路径
不同不足以证明隔离。fresh 创建身份仅在本次启动内存中持有，已有 setup runtime/build-lock
目录不取得该证明；拒绝时不删除、移动数据根或改写账本以制造全新状态。

fresh 失败恢复的外来监听身份仅存在于本次内存记录，不写入 ledger/journal/日志。持续根与
lease 身份、全部本次对象退出和原监听事实一致时才恢复原 controls 字节；未知或替换保留 intent。

独立端点 helper 的 `install/endpoints.json` 是运行时元数据，不是第二份依赖或研究事实。
启动链的 origin helper 对两份 `.control` 记录保留 token/其他有效字段并改 URL，
不迁移数据或凭据；原始回滚字节只留在内存，持久中断标记没有 token 备份。

Native 在可信正常 creator 补齐缺失记录后开始事务；Docker 首次两份都缺失由正常 guest
creator 初始化，单缺失由受管 prepare-only guest 先补齐。host 保留已有文件身份并在guest
退出后复核未被替换，再对两份可信文件建立事务基线；不认领外来替换。
端点CAS恢复生成新revision，不覆盖并发发布或另一模式记录。

固定Docker bind中的私有叶首建不读取认证或凭据；创建阶段允许的父owner映射只限root到
当前进程UID/GID，随后重新完整验证节点。已有文件、叶目录和canonical数据根均不chmod/chown。

新建Compose调用的launch label通过私有临时目录内的最小配置overlay提供，退出后清除。
它不含凭据或用户内容，不写入接受摘要；持久化数据与秘密不参与失败容器回滚删除。

Docker 凭据记录继续位于独立凭据 bind 的 `private/` 子目录，重建后验证并复用；
Docker Doctor schema 1 的 `volumes` 安全类型投影为 data=bind、state=tmpfs、logs=bind、credentials=bind；新增 logs 为固定非秘密类型字段。`verified` 仍只由实际容器 inspect 归属/挂载核验成功决定，缺失或不安全容器为 false；只读查询不创建日志目录。
运行状态为临时 tmpfs 的 `runtime/` 子目录，每次正常重建认证。旧宿主 runtime 不再挂载，
不迁移或删除，不复制 Native Keychain，也不改变 canonical data-root。

Docker 接受摘要 `install/docker-manifest.json` 是私有、限长、禁止 alias 的部署状态，绑定
image ID 与构建合同，不能充当研究数据。候选健康失败或发布失败只回滚本次已确认归属的
容器；共享研究数据、独立凭据与旧接受镜像保留。模式提交失败恢复旧接受摘要字节。
显式离线 repair 只可非 force 移除已证明停止且归属正确的旧容器，不删除其镜像或挂载数据。

双运行时不复制或分叉研究事实：Native 与 Docker 依次 bind/读取同一 `~/.research-workbench/research-web/`，会话、附件、DataHub 快照和产物仍使用下述相同文件合同。模式切换先停止并确认旧模式退出，禁止并发写。Native PID 账本保留自身 `run/` 路径，认证与构建锁沿用既有产品 `runtime/` 目录；Docker 运行状态、认证及启动器生成的 `build-lock.json` 位于容器 `/state/runtime` 私有 tmpfs，每次正常启动重建。宿主 `run/docker/<installation-id>/logs` 仅用于持久日志 bind，旧宿主 `runtime/` 内容原样保留、不迁移；Docker 凭据仍单独存入 `secrets/docker/<installation-id>/` 并 mount 到容器，Native 系统 keyring 不自动迁入。安装摘要分别记录 Native 与 Docker 事实，不能互相证明健康。卸载默认保留数据和秘密，任何清理需独立授权及备份。

Web 安装清单位于 Research Workbench 私有数据根的 `install/manifest.json`，只保存代码/依赖版本与
摘要；CJPY wheel、Web 锁和 DSH 闭包均以哈希核对。清单和安装日志不保存 `CJ_KEY`、模型密钥、
Cookie、环境变量值或用户文件正文，也不改变会话数据集/产物目录。

Gold 与 Dollar 快照分别位于产品数据根的 `frameworks/gold/` 和 `frameworks/dollar/`，采用各自严格 schema（Gold V2、Dollar V1）、内容 revision、2 MiB 上限和同目录原子替换。路径解析前拒绝任何现存符号链接组件；识别到旧 Gold V1 结构时先保留单份 `snapshot.legacy-v1.json` 再安装确定性 seed。框架快照不进入 Automation 事实索引、会话正文或资产数据集。

Phase 2A 另在 `<RESEARCH_DATA_HOME>/mcp-registry/` 保存非敏感 Registry 索引以及按 Registry
隔离的原子缓存。官方 `/v0.1` 的不透明游标、ETag 与同步时间只随成功结果提交；网络或上游失败
只把最后成功缓存标记为 `stale`，不会用空结果覆盖。缓存目录元数据经过 schema 校验和长度限制，
以 Unicode plain text 保存名称、描述、包/远程元数据，拒绝控制字符和 surrogate，不保存 HTML entity
编码。Bearer/OAuth 秘密不进入这些 JSON、会话、资料快照或日志，而由系统凭据库服务
`ResearchWorkbench.MCPRegistry` 持有。

Phase 2B 在 `<RESEARCH_DATA_HOME>/mcp-runtime/` 保存不可变安装清单、安装状态、启用清单、
工具 schema/风险策略、会话授权快照和人工审批元数据。短期确认令牌绑定完整规范摘要并防重放；
本地包只从已验证 staging 原子发布到独立安装目录，远程目标只保存规范化端点。环境变量值、
OAuth token、清单完整性密钥和 loopback 控制密钥分别由 `ResearchWorkbench.MCPRuntime` 系统凭据
或私有控制文件持有，不进入清单、会话快照、浏览器响应或日志。删除安装前必须停用 Runtime；
健康失败保留安装记录并原子恢复上一份启用清单。
PyPI 安装使用 staging 内的私有 home、临时目录和缓存；当精简解释器没有 pip 而宿主已有 uv 时，
额外使用 staging 下的 `.uv-cache` 并禁用用户级 uv 配置。该回退不会新增持久数据类别，也不会读取
用户缓存、改变清单或放宽离线 wheelhouse 边界。
staging、安装 payload、清单与确认令牌重放目录在 Windows 上以目录类型、符号链接和重解析点
作为结构证据，不使用 POSIX mode 投影代替 ACL；POSIX 仍要求 group/other 无权限且目录属于当前用户。

Phase 2C 在同一本地数据根中原子保存 Automation、AutomationRun 和非敏感投递渠道投影。任务记录
锁定目标种类、ID、版本、内容 SHA、输入模板、工作空间、输出格式、允许的 MCP 工具快照、日程与
投递引用；Run 只保存计划时间、触发类型、会话 ID、研究/投递状态、稳定失败码和重试关联。渠道
URL、SMTP 密码与 Webhook 签名秘密由 `ResearchWorkbench.Delivery` 系统凭据库持有，不进入 JSON、
浏览器响应、会话或日志。默认外发仅含状态、摘要和本机会话链接；产物引用须逐任务显式开启。

## 一个数据服务，两种消费者

DataHub 在 FastAPI 进程内运行。Web 通过“能力中心 → 数据”浏览业务数据能力、登记来源及其绑定矩阵，`local_cache` 是兼容的本机投影。DSH 通过十域 48 个规范业务工具取数。通用 MySQL 配置与会话文件位于当前设备数据根，密码由系统凭据库隔离。Broker 在每次调用时按最新状态选源，无可调用 Provider 时返回明确错误。

统一连接中心由 `datahub/connection_center.py` 汇总来源声明、非秘密配置、系统凭据存在性、平台能力、最近探测和 Runtime 适配状态；`datahub/connections.py` 仅原子保存 `<RESEARCH_DATA_HOME>/connections/` 下的非秘密 JSON，秘密通过系统凭据库按规范化 data home 服务命名空间和来源/账号键隔离。`datahub/probes.py` 执行有界诊断：Wind 沿用本机登录会话，iFinD SDK 探测登录后在 `finally` 登出，Excel 与插件只有实际心跳或工作簿探测才能标记可用。保存配置或检测成功都不自动等价为 Provider 可调用。

旧环境变量迁移先返回只含“是否存在、冲突、目标来源”的预览；执行时要求来源白名单与二次确认，先写入并回读系统凭据库，再原子清理 `.env` 对应项。配置文件、凭据或 `.env` 任一步失败时恢复原始字节、权限和旧凭据；DSH 模型密钥不进入该流程。

会话软删除不改写任何资料或文件，墓碑保留期为 30 天。永久删除必须先由 DSH 确认原生根会话及其级联子会话已删除，随后 Workbench 才删除该产品会话目录中的附件副本、数据集快照、产物、`.control/calls/<session>`、`.control/snapshots/<session>` 和索引记录；若原生确认失败则保留全部文件与墓碑供后台重试。会话内已发布能力快照保持只读封装；清理时仅为产品根目录内的真实目录恢复所有者写权限，不跟随符号链接。文件系统清理失败会保留带 `native_deleted_at` 的墓碑，后续重试不会重复调用 DSH。DSH 内容寻址的全局附件对象可能被多个会话共享，不在单会话删除中误删。

全局 Artifacts 目录只枚举未软删除会话；显式访问已删除会话仍返回 `410 session_deleted`，恢复后才重新进入目录。Artifacts 错误属于研究会话页面，资产观察既不请求该目录，也不继承此前页面的错误状态。

目录读取只访问 `datahub/catalog.py` 的静态声明，不实例化旧 Connector、不联网、不启动 Excel，也不产生供应商费用。目录分别展示代码存在、完成适配、配置齐备、依赖齐备、允许调用和最近健康状态；只有完成 Provider 适配且满足条件的绑定才进入自动路由。东方财富基金和财联社可直接调用；天软 CJPY 已实现证券目录、交易日历、历史行情和实时快照 Provider，但本机缺依赖或授权时保持 `blocked_dependency` / `blocked_config`，其他登记能力不会借来源级状态冒充已实现。

现有 Provider 闭环补强不改变该目录、Broker 或快照拓扑：AKShare 探针改用固定域名、10 秒总墙钟可取消异步流和 16 KiB 上限的真实交易日历请求，并与业务查询共享容量门闩；天软将精确的 `cjpy==0.5.2` 保持为厂商可选依赖，厂商 wheel 由离线哈希锁约束，实时快照只查询上海时区最近 14 天，历史类请求要求真实合法且正序的日期；MySQL 按驱动缺失、认证、权限、库缺失、忙碌、网络和 TLS 映射稳定安全错误码。三类 Provider 都只记录安全码和异常类型；天软还会拒绝响应的键或值中的当前 Token 反射，不把 SDK、数据库或网络原始错误正文写入日志、快照或 API。公共来源的真实成功不替代天软 Token/许可或 MySQL 可达只读测试库的逐项外部验收。

Wind DataHub Provider 只把已登记的业务能力、数据集、字段、日期与复权枚举映射到现有
`WindAdapter` 方法；请求不能携带公式、表达式、文件路径或凭据。行情、快照、指数、财务和市场
活动仅在口径可证明等价时返回固定字段、类型、单位和日期映射的标准 `BusinessResult`。指数只登记
可真实执行的实时行情 `quotes` 子集；宏观/利率与基金持仓在现有适配器没有等价方法，因此不登记为
Wind 已实现绑定；现有 `fetch_block_trades` 是龙虎榜而非大宗交易，也不纳入市场活动数据集。
DataHub 只把 xlwings/Excel `WindAdapter` 视为依赖就绪，`client_api` 偏好或仅有 WindPy 不会令
Runtime 暴露必失败能力，Wind binding 市场固定为 `.SH`/`.SZ`/`.BJ` A 股。自动查询每次使用隐藏
独立 Excel 应用和专用 workbook，finally 不保存关闭，绝不选择用户当前工作簿；同步调用在容量为 1
的 worker 中执行，18 秒 deadline 后仍保持单飞直到 Excel 返回并完成清理。quit 无法确认时保留
client 所有权并 poison Provider 至进程重启，不再实例化 Excel。响应逐行核对证券身份
和请求日期，未知返回列、关键字段全空、越界日期、未登录、SDK 方法缺失和超过
5,000 行的响应均失败关闭。Wind `market_bars` 与 `market_snapshot` 只支持显式 `asset_type=stock` 的股票，指数继续走
`index_data` points 映射；日线行情、资金流与融资融券在 adapter 初始化或可用性检查前验证起止
日期并限制最多 60 个日历日，不从返回代码或代码外形猜测资产类型。请求字段部分缺失或历史响应
未覆盖请求终点只返回 partial，不把供应商截断误报完整。
5,000 行分别失败关闭，不回退其他来源、不截断也不制造数据。

上游仅接受注册来源 ID 和能力限定参数，不接受任意 URL、模块、路径、请求头或凭据。`datahub/broker.py` 先按能力绑定、启用状态和覆盖条件筛选，再选择单一 Provider；显式来源默认不静默换源。访问边界限制域名、重定向、体积、时长及取消；请求失败与空数据不同，返回状态、原因、尝试来源和实际覆盖。原始响应留在私有区域，解析数据以 JSON/CSV 和 Manifest 保存至当前研究可读资源目录。

桥接上限为 22 秒；AKShare 与天软同步 Provider 在 15 秒内返回终态。超时写出 `failed/deadline` 快照而不是顶层活动异常；第三方同步调用若仍在运行，每个 Provider 的单线程门闩让新请求快速返回 `failed/provider_busy`，避免排队和线程累积。Python 不能强制终止已经进入 SDK 的线程，因此该线程仍会运行到供应商调用自行结束。

主任务准备资料后，子 Agent 读取同一组数据集引用。升级 FinGPT → Claw 时复制并验证目标会话资料，保留 origin dataset / manifest hash 与新 ID 映射，避免让新会话访问旧路径。

## Report Workflow 的 Excel 与文件链

具体报告的 Word/PPT 模板、Excel 底稿、映射、校验规则和交付格式属于不可变 Workflow 版本。运行先复制母版到独立 Run 目录，再由 `report_workflows/workbook.py` 串行控制本机 Excel：检查声明的 Wind/iFinD Provider，刷新、完整重算、等待稳定、保存并产生刷新 manifest。插件未登录、公式错误、日期或必填项不合格、异常零值和超时均进入 `blocked_data`；没有显式字段及口径等价映射时不使用 DataHub 或旧缓存替代。

`integrations/` 内的协调器只保存不含秘密的状态证据：启动先恢复原子快照，再异步探测；数据源和本机设置页的“重新检测全部”会创建真实批次。配置或环境指纹变化使旧证据过期，但保留最近成功时间。账号、终端和可能计费来源必须先取得逐来源自动探测授权。

旧版报告合同的`report_workflows/tooling.py`只从刷新后的运行副本提取有界内容，并一次性生成 `report-data.json` 共享快照及 SHA-256。Claw 父任务和至少两个真实子 Agent 读取同一快照，不重复刷新。模型只负责生成会话自有的 `report_payload.json`；即使 Claw 提前创建了同名 Office 文件，Report Workflow 也必须经 `report_rendering.py` 与 `report_render_script.py` 做确定性模板组装，再由独立交付检查重开文件、检查 HTML 非空、占位符、数据日期和文件哈希。PPTX 占位符按段落合并 `<a:t>` 文本片段后替换和检查，跨文本片段的残留同样会被拒绝。Payload 可按 `*_blocks` 家族组织，但显式 `missing` 始终优先于解释文字：缺失区块可显示原因，不能因此通过完整交付门禁。Claw 回合结束只进入交付检查，缺 Payload、投影失败、必需区块或约定格式时保持 `delivery_incomplete`。

本机集成的 Wind 真实验证不读取报告 Workflow 母版，而是在独占空白工作簿中执行最小厂商公式；报告刷新由各 Workflow 按自身资源、校验和时限独立判断。iFinD HTTP 探测继续读取 DataHub 的非秘密配置与系统凭据库秘密，按登录、健康、最小只读查询、登出的顺序执行，响应和日志均不包含令牌。

如果 Payload 晚于父回合结束才写入，重试仅在当前会话和当前 Run 的文件边界内查找新建或更新文件，直接恢复确定性组装，不再刷新 Excel 或重启 Claw。旧历史产物、附件和运行前已有文件均不计入本次交付。

## 资产与主题查询及快照交接

`workbench.py` 为资产观察、基金数据和研究情报中的主题检索提供既有产品 API。前端取消研究台主导航，但查询持久化的 `assets/funds/market/industry/documents` section 与 HTTP API 保持；新闻、研报、公告分别映射原 `market/industry/documents`。页面打开只读取目录、历史查询和资产个人观察；上传材料、数据集与生成文件从来源会话查看，不再展示跨会话文件总览。用户提交后才创建源会话并调用 DataHub；查询状态与幂等键写入产品索引，最终数据仍以 DataHub manifest 和文件为准。

“交给 FinGPT / Claw”先验证所选 dataset 确实属于来源会话，再新建目标会话，将选定 dataset 逐文件复制并复核 SHA-256，最后把页面筛选、来源、截止时间和 dataset 映射写入 `inputs/page-context/`。页面上下文上限为 64 KiB；查询与交接分别通过幂等键及准入锁防止并发重复创建。交接不重新联网，不创建符号链接，也不让目标会话读取源会话路径。

基金数据使用 `fund_data` 的基本资料、净值、分红和披露持仓四类查询，不借用股票通用区块。恢复历史查询后，交接上下文从该查询实际 manifest 恢复参数、来源和截止时间；当前未提交的表单不能替换快照原上下文。页面按归属隔离异步结果，迟到响应不覆盖其他视图。导航迁移不改写查询、快照、自选、笔记、提醒或模拟记录，不增加资产与研究产物关系。

模块依赖图和研究时序图继续描述同一 Host/DataHub/DSH 调用链；图中“研究台查询与快照”是沿用 `workbench.py` 的兼容模块称谓，表示本节查询/交接链路，不代表仍有研究台主导航。前端路由投影重分组没有新增服务、存储或执行关系。

资产观察通过 `ui/asset-workspace.mjs` 恢复为独立产品入口。概览、历史行情、财务、资金与交易事件、公告、新闻、研究资料、同类比较、主题暴露和来源口径逐块保留真实状态；历史行情有数据时显示 OHLC K 线、MA/BOLL、成交量、成交额、MACD、KDJ、RSI、换手率和细行情栏，技术指标仅在浏览器内由当前 DataHub 快照确定性派生，不写回或伪装为来源字段。DataHub 标准行的 `turnover` 是成交额，`turnover_rate_pct` 是换手率；UI 分别映射并对缺失值保持未知，不在两个口径间回填。AKShare 财务摘要的布尔缺失哨兵在 Provider 规范化时写为 JSON `null`；历史快照仍可读取，但财务表按缺失值显示 `—`，不会改写原不可变文件。自选、观察笔记和提醒仍存放在 Research Web 数据根，不依赖旧 PostgreSQL，也不恢复旧 Agent 委员会、信号、情景或回测链。

## 报告 Workflow 资源与迁移

华安ETF周报的显式`weekly_production`策略是同一资源包内的继任合同。主管理员准备未发布版本，
发布后仍须真实手动定稿才能启用日程；旧版本和旧记录不补写质量状态。原旧版的Excel/payload
说明继续适用；新合同的数据、正文和定稿规则见[周报生产合同](../../research-web-etf-weekly-production.md)。

新合同从已授权的私有DataHub取数，保存原始响应、报告期、交易日历、等价对照与哈希。
`report-data.json`绑定本期数据；`weekly-facts.txt`及允许新闻缺口的Host记录由实际输入重建，
不是模型声明。规范`research-report.json`及同版中文presentation是正文真源，Host只将它投影为
`report_payload.json`供原版式渲染。Run副本更新三份工作簿、图表缓存、嵌入数据和日历，母版不变。

`weekly_quality.py`将规范正文、任务合同、快照、模板、工作簿和实际产物共同绑定；执行、交付、
质量和定稿独立。正文或文件改变后旧质量不适用于新字节；`last_finalized_run`与不可变正式归档
保留上一份成功稿，新失败、重启或未知提交不覆盖它，也不自动重发付费研究。

具体报告不再放入研究台的通用“报告页”。`report_workflows/` 管理每篇报告的不可变版本、资源、运行和日程，`report_workflow_routes.py` 提供产品 API，Claw/DSH 是唯一研究执行引擎。Word/PPT 模板、Excel 底稿、映射、素材和交付规则属于该 Workflow 版本；每次运行复制到独立 Run 目录，不能修改母版。

启动迁移优先读取 `~/.research-workbench/research-web/report-projects/` 中已经管理的原项目；只有该目录无项目时才回退仓库旧目录。迁移对每个文件核验类型、路径和 SHA-256，拒绝链接与越界，支持 dry-run 和幂等重复执行。当前实际目录包含创业板50周报、华安ETF周报、华安ETF投资风向标和 AI 周报；前三者已发布 v1，AI 周报因资源不完整保持 `needs_attention`。历史产物只建立只读索引，不伪装成新 DSH 运行。

Excel 刷新由受控 `workbook_refresh` 逻辑在运行副本上串行执行。Provider、登录态、公式错误、数据日期和必填单元格校验失败时进入 `blocked_data`；只有 Workflow 明确声明等价映射时才允许 DataHub 备用，不能按文件名猜测公式来源或静默切换口径。

详细已实现来源和口径见 [DataHub 模块](../../research-web-datahub.md)。来源截止时间、报告期、抓取时间、请求与实际范围、分页结束和覆盖不足必须分别保留。数据集存在不代表资料完整。

## 文件安全边界

上传支持 PDF、图片、Markdown、CSV、XLSX，单文件 30 MiB，每批最多 20；模型图片内容另有单张 8 MiB / 合计 16 MiB 限制。上传成功不是模型已阅读证明。

文件 ID 和会话归属由索引解析，不接受浏览器传入任意磁盘路径。服务通过不跟随符号链接的目录描述符安全读取；跨会话、路径穿越、链接风险应拒绝。

研究脚本只在当前会话 outputs 写入，在 inputs/resources 读取。使用本机已验证的内核限制及环境白名单，不能因创建/import Skill 获得更多宿主、Shell、网络或依赖安装权限。

HTML 产物使用无同源权限的 sandbox 预览与限制 CSP。下载不执行文件。应用凭据不得暴露给生成页面。

## 独立交付状态

`delivery` 是会话详情中的独立字段；不是 DSH 的运行状态。

| delivery.status | 条件 |
|---|---|
| `pending` | 已受理但父/子任务未结束，或尚无完整确认条件 |
| `admission_unknown` | 受理收据 pending/unknown，等待原生日志关联 |
| `not_required` | 本任务未要求文件 |
| `completed` | 所有要求格式都有本次新增/更新且验证有效的文件 |
| `incomplete` | 有要求格式缺失或文件无效；保留有效部分及缺失原因 |
| `verification_failed` | 沙箱检查失败、文件太多、文件变化、响应无法验证，或明确停止且父子任务已确认空闲但缺少原生终止事件 |

提交前记录 outputs 哈希基线。只检查本任务新建或哈希改变的输出，不把附件、历史文件或聊天文字当作交付。候选解析限单文件 16 MiB、每会话 100 个输出；Office 文件须实际重开且包含内容，XLSX 须有表头和数据行。解析在严格沙箱完成，发布前再次核对文件大小/哈希，防止检查后被替换。

`required_formats`、`missing_formats`、`files`、`reasons` 和 `checked_at` 支撑界面展示。格式检查不能证明数值、引文或研究结论正确；研究质量仍需使用者复核。

停止异常复核直接记录失败原因，不解析文件；只有完整原生结束证据才进入实际文件校验。收据内部的停止意图不暴露给模型或浏览器，错误码与解释可见。详见 [交付实现](../../research-web-delivery.md)。

来源：`delivery.py`、`delivery_validation.py`、`store.py`、`sandbox.py` 和 `datahub/`。既有协议、文件安全、取消、自动工具过滤、数据快照与真实文件验收在本次 UI/能力改动后需要重跑。

产品索引和 Report Workflow 目录的文本元数据固定使用 UTF-8 读取与原子写入；Windows 默认代码页不得改变中文内容。文件归属、目录结构、原子替换和单 worker 边界均保持不变。

DataHub 控制文件、调用收据和会话快照在 POSIX 继续使用目录描述符和 `NOFOLLOW`；Windows 使用规范化路径回退，并拒绝重解析点、非普通文件、硬链接、越界路径、超限内容及打开前后身份变化。Windows 快照继续以同目录临时目录和原子改名发布，目录 `fsync` 明确跳过；此修正不改变会话快照格式。

DSH 认证控制文件在 POSIX 继续要求私有 mode；Windows 不把 POSIX mode bit 当作 ACL 证据，而是校验普通文件、单硬链接、大小、重解析点及打开前后身份。下载采用相同的 Windows 身份核验。永久删除只在产品根内恢复真实目录和普通文件的所有者写权限，不跟随链接或重解析点。

连接配置仍先刷新临时文件、关闭句柄并原子替换。POSIX 随后刷新父目录；Windows 明确跳过不支持的目录 `fsync`，不把跳过记录伪装成持久化成功证据。

三个 Phase 2 功能默认开启只改变服务装配条件，不创建虚假目录记录、安装清单、授权、Automation 或交付渠道；对应事实仍只在用户显式操作成功后原子持久化，环境变量设为 `0` 时保持原数据不变。

Method 的会话证据独立写入 `<session>/.rwb/method-trace.jsonl`，单行只含 `method_id`、`version`、
`source`，文件总量限制 64 KiB。Runtime 使用 no-follow 文件句柄、普通文件检查和同步写入；产品读取
同样拒绝链接、异常类型、超限或无效字段。该文件不是研究正文、产物或数据快照，不进入跨会话共享。

## 2026-09-23 稳定性变更回执

本轮重启活动授权和目录读取有界化不新增或迁移持久数据。会话索引、资料快照、附件、产物、交付
收据、能力版本、Automation Run、系统凭据库和清理语义均未变化。各目录独立的 pending count、
generation、逐资源 settled 和 latest-request-wins 都是内存请求账本；只有 runtime 的 pending/settled
failure 会投影为可见 connecting/offline，且不会写入新的缓存或文件。数据文件关系和相关架构图保持不变。

DataHub 连接凭据以公开 canonical data home 的 SHA-256 后缀隔离系统服务；账户标识与非秘密 JSON 保留。旧全局服务不读取、不复制、不删除，升级后需在所属实例重新录入；旧记录可供旧版回滚，不写秘密备份。

## 设置闭环阶段3：当前能力范围

DataHub快照增加非秘密authorization_fingerprint，来自配置、实例命名空间和原子配置文件身份，不读取或散列秘密值。旧快照留作审计；新查询/回执/缓存重用须重检当前授权与配置版本。脚本只获当前准入版本和已授权dataset目录；旧resources/skills和全集版本快照不可作为执行许可。


## 单一兼容模型连接

兼容模型连接只在产品状态中持久化非秘密字段和公共revision；秘密仅存于实例系统账户RESEARCH_COMPAT_API_KEY，与原RESEARCH_DSH_API_KEY分离。地址变化不继承旧Key，文件/环境不作为模型回退。GET model-connection复用私有鉴权通道，不返回秘密；数据快照与商业数据账户合同不变。

Docker 持久数据与私有凭据挂载保持既有归属检查；Windows DACL 未验证继续阻断。Office/Wind/Tabbit 宿主能力不会因挂载可见而开放，跨模式不隐式迁移秘密。

## 结构化Office文件操作

现有报告执行器承接会话document-operations：读取已登记文件，生成新文件或按有限段落、单元格、文本对象目标修改副本。输入来自Store安全文件身份；原生执行未接通时明确unavailable，不用文件结果冒充原生成功。文件模式沿既有Seatbelt sandbox，无新增宿主文件/子进程/网络权限。

Word复杂字段/对象/修订及多段表格单元格拒绝修改；Excel文件模式保留公式但显示not_recalculated；PPT以presentation关系定义展示页序，文本对象按shape ID定位，保留未改页原始字节及被改页命名空间，生成须有登记模板。处理范围仍需真实产物及页面验收，ZIP片段合同不能证明PowerPoint可打开。

写操作先落本任务独占暂存文件；完整响应及输入指纹复核通过后，以不覆盖的发布方式接入原outputs下载目录。输出冲突不覆盖已有文件；失败暂存不成为可下载成功产物。日志只记录格式、操作、状态和异常类型，不记录文档内容。

普通会话文件面板现在提供三格式生成及有限局部编辑表单。Word/Excel通过结构化字段生成；PPT缺省复制`office-template.pptx`中性两页布局，也可使用已登记模板，生成内容匹配标题/正文对象ID2/3，不承诺任意模板的语义槽位兼容。该资源一次构建后随产品源码交付，产品不依赖开发机python-pptx。模板变更和布局可用性仍须实际PowerPoint验证。

原生模式由同一文档业务入口委托现有LocalIntegrationManager和受监督工作进程，不进入文件处理sandbox，也不开放通用脚本或路径接口。Word仅支持简单标题/单行段落及单表格，编辑只写选中目标；Excel使用已准入副本的独立实例、真实重算与重开值，PPT使用受控单文件系统打开及原地保存。可用性、功能结果和清理分别记录，失败不能发布产物或改称文件模式。既有Host、Store、报告sandbox及本机执行边界保留；新增的是有限操作合同及连线，未新增后台服务或通用Office平台。

Runtime私有文档调用的等待边界与执行边界分开：文件模式仍为35秒；原生模式等待195秒，覆盖Host既有180秒执行及10秒协调上限，并留5秒传递结果。该等待不会延长Host的10秒准备、30秒单步及190秒监督总限；调用者取消信号仍合并进入请求，不授权额外执行或自动重试。

Word原生新建使用专用save-as接口并显式选择DOCX格式；HFS文本路径在进入Word的tell上下文前从受控任务路径转换。转换语句放在Word上下文内的真实只读探针曾返回空值，不能把这种空参数交给保存接口。该接口合同和上下文测试不替代实际保存/重开/读回证据；失败继续记录原生错误及独立清理状态。

Word单文件交接沿已有PowerPoint模式通过正常LaunchServices打开受控副本，按完整HFS路径与saved状态确认归属后才使用文稿引用。原生新建先准备不含请求内容的空DOCX作目的文件交接；关闭该空文稿后，Word自身执行make new document，再写入与保存。空交接文件不计作原生新建或功能通过。原始输入仍保持不变，未验证引用不关闭，共享Word不退出；交接、真实创建及最终读回均须各自有实际证据。

Word目标段落/单元格的多run只有rPr规范化字节完全一致时允许编辑，真正混合格式继续拒绝，不忽略字体、语言或其他属性。Word段落集合计入表格行结束段落，映射同时计数XML段落与表格行；段落写入范围排除结束标记，以保留后续表格和段落边界。标题读回从段落取得样式对象，与该文稿内置Title的本地化名称及built-in标志比较；区分大小写的比较在Word tell之外，原加粗及全量内容校验保留。
staging 修复只作用于镜像只读发布资产，不删除或迁移产品数据、凭据及 Native 目录。包根开发目录与深层运行时代码区分，文件内容和 manifest 哈希继续逐项绑定。

正常 Hot Native 模型使用配置指定的已有 model_budgets scope，累计额度不会随重启/日期改变。input-v2 缓存身份仅绑定模型参数、输入和提示版本；旧价格身份的回执和未知尝试在同一 schema 栅栏查询，预留前原子复查。历史回执 resultKey 和原费用记录保持原值，不转写或退款。当前联合研究快照备份仍未完成。

迁移14新增不可变 model_control_requests，保存 UUID、操作者、理由、输入 hash、前后状态与响应。模型尝试增加 abandoned；保留费用和唯一输入阻断，只有已有 receipt 才可进入 received。累计预算不因重复授权而重置。定价配置、研究快照联合恢复及恢复后的预算核对仍待完成。

用户定价保存 hot/pricing/YYYY-MM-DD.json 与内容hash归档；原记录保留，当前指针原子发布。目录/文件 private 属性及实例/项目绑定校验；已可见但目录fsync失败的回执带hash和durability unavailable，重放补验。其备份/恢复整合仍待完成。

浏览器旅程读取原PG不可变版本而非复制数据，展示发布时间与取得时间分离、未知发生/生效时间、原文hash与频道判断。准备/恢复保存非秘密来源基线、预算快照和清理回执；不把临时框架采集输出计为Hot原文或研究快照。

Migration15增加briefs head、不可变brief_versions与brief_requests。版本保存冻结输入/哈希，UUID参数hash与版本映射同事务发布；既有材料/原文/模型账本不变。内部signed读取复验完整性，后续仍需研究原文副本与联合恢复。

简报网页预览只读取保存的payload。Markdown文本哈希不同于冻结payload哈希；Node分块读取精确正版本，Host有界组装/核验后才发送完整附件，失败不发送部分文件。导出不写Store、不生成研究会话、不改Hot原文，未知创建仍重放原UUID。

原验收库现保存浏览器生成的两份真实简报version1，内容hash与实际下载字节分别核对，刷新不会新建版本。测试基线按proofId隔离且写一次；失败恢复保留FAIL与独立角色收尾状态，实际预算账本不因故障注入或重跑重置。

### Office 两条能力与任务清理的页面投影

本机设置页在 Word、Excel、PowerPoint 各自行内分别显示文件处理和本机操作。文件处理的固定 capability 标记仅表达 Mac 文件业务所需的项目依赖/内置模板就绪，操作仍受既有文件身份、有限内容、版本检查及沙箱约束；不从 Office 安装、授权或模型生成结果推导。其他平台保持未验证，不新建后端或文件回退。

本机操作沿既有显式验证与有效期判断；过期或实例状态变化保留最近时间和失效说明，不提升授权或可调用。最近有效验证只将既有安全诊断的最后完成步骤、功能和清理结果投影到现有 detail，不增加持久协议、路径或秘密。普通刷新不启动 Office。文档业务结果同时显示清理已确认/未确认/失败/未创建，下载产物和功能状态独立保留；没有清理证据时明确未确认。该展示不更改原生执行、保存重开、取消或归属边界。


## 研究情报统一入口 · 2026-10-12

主导航统一为“研究情报”，本地热点与事件在 `#/intel/hot`，六个外部栏目在 `#/intel/*`；新闻/公告旧地址保留证券参数转入资产观察。旧 `#/workbench/hot` 链接保留视图/事件参数后转入本地页。两类页面共用栏目导航、主题与Host；本地版本证据和Golddata外部只读数据保持身份与覆盖来源区分，外部读取不写Hot、领取任务或调用模型。Hot未启用时，外部栏目与设置继续可用。

恢复的DOCX切片通过 `GET /api/research/hot/briefs/{brief_id}/docx?version=<固定版本>` 从签名/哈希核对的冻结输入生成并保留私有产物，复用报告DOCX生成器；导出不创建会话、不调用模型、不外发。该路径尚需完整产品/恢复验收，局部测试不代表研究闭环完成。


## Hot完整已存储原件冻结 · 2026-10-12

研究输入先固定简报ID、正版本及所选材料ID。Node在只读一致快照中取得对应不可变材料版本及原始响应，核对版本内容哈希、原URL身份和截止时点，并保存完整存储文本；后续更正不回填旧输入。清单绑定逻辑实例、简报哈希、频道判断和截止时间，每个原件有独立字节数与SHA256。RSS响应不等于链接网页全文，同页其他条目不扩充选材。

私有签名RPC的清单和原件均按32KiB分块。Host保留生产者规范JSON字节，避免Python/JavaScript小数重序列化差异；另核对原简报锚、实例、材料选择、文件名、偏移和最终哈希，整个重建有15秒期限。超限/取消/缺页失败，不发布部分文件。当前产物仍为内部冻结输入，尚未放进DataHub会话目录；接下来必须使用真实目标会话及既有私有快照目录校验，不能虚构来源会话或引用可变库记录。


## Hot会话原件副本与运行映射（schema16）

PG research_inputs在任何原生副作用前保存固定输入、规范清单字节/哈希和预留session UUID；research_runs仅按版本CAS推进，research_operations保留请求/前后状态/代次/回执，输入与审计不可改写。唯一迁移/业务写入所有者仍为Node，worker无这些映射写权限。

Host在既有Store保留匹配的hot_origin，再调用现有DSH session.create/selectModel/rename。创建未知时先查固定原生ID；存在且归属一致才确认，未知缺席不自动重发。只有取得原生创建确认的目标会话可发布Hot证据。DataHub以hot_evidence快照种类直接保存固定原件；不伪造Provider查询或来源研究会话。

public inputs完整写入并fsync后，private快照UUID目录才作为目录提交标记。确定性dataset ID、固定准备记录和逐文件哈希支持同请求重放与公开目录已发布/私有未发布的中断恢复；错误/异名内容拒绝，不覆盖既有资料。普通copy_selected/升级也复制这些独立原件，取得时间不改成复制时间。Hot原库不依赖研究会话存活，删除会话不删除Hot原件。


2026-10-13续跑：Snapshots.admit_hot_script核对created/purpose、run/instance/manifest和私有快照文件hash，安全FD有界读取最多40个原件后validate_bundle；仅许可会话所属资料副本，不引用可变Hot对象。


Hot报告固定绑定PG deliveryKey，核对读取原RWB_HOT_EXECUTION回合，不使用会话后续任务的交付或终态。当前文件SHA须在完成状态条件提交前核验；pending通过原严格沙箱校验，未核对不能判失败。Word由已校验MD确定性转换并复验来源hash。

当前报告核验沿用Delivery的最多100文件、每文件16MiB合同，64KiB分块哈希；不按5文件或累计16MiB截断后推导失败。联合归档的选定会话metadata计入64MiB展开总量，最终ZIP也须在同上限内才签成功manifest。PG inventory直接保存规范JSONB文本的哈希，encoding为postgres-jsonb-text-v1；旧JS数值inventory存在不可逆碰撞，旧档保留但自动恢复拒绝认证，要求从原库用新版重新备份，不能仅重签旧manifest。

ReportLab 初始化需读取当前目录；PDF helper 在已授权输出目录初始化，再恢复工作目录，未增加沙箱目录授权。底稿 JSON 在三份唯一产物生成并重开后以临时文件替换发布；质量还要求独立交付验证哈希一致。

## 历史子会话模式兼容 · 2026-10-13

不会删除或重写旧子会话数据来修复列表。父历史与会话文件保持原归属读取，子历史在执行模式未知时明确不可用。

PR96 与既有 Fernet 模型桥共用唯一私有 stdio 接口；默认 `native-keychain`、常规 staged `docker-encrypted-file` 语义保留，管理器仅显式绑定 `docker-encrypted` 选择 AES-GCM。两种 Docker 格式与主密钥布局独立，混合绑定或外来格式失败关闭，不转换密文、不删除旧 Key、不回退。四操作与固定 ref 保持；来源如实区分，configured/Doctor 不证明真实生成。

AES 载入检查每个 JSON 的 canonical 外层记录、完整封装、版本/实例及固定 namespace/ref 文件名，并认证密文；正确旧树只读通过，外来/未知记录拒绝且保留原字节。

## 受限CSV计算证据

结构化research-report.json可选calculations，最多4项，每项精确包含id、source_id、source_sha256、operation、weights、terminal_shocks。source_id为当前允许input的file:ID，source_sha256为完整实际文件摘要，不是12KB摘录摘要。operation目前仅buy_and_hold。权重列1至8个，非负且精确和为1；冲击列必须属于权重列，区间[-1,1]。不接受其他字段、路径或代码。

Host按CSV行序（不推断日期）归一化首行价格，计算静态初始持仓组合收益、路径最大回撤、仅修改末值价格的情景收益及行数。固定规范列序，Decimal精度34、ROUND_HALF_EVEN，比例结果固定10位小数，period为完整输入样本，单位ratio；行数单位行。正有限价格在1e-18至1e18，数字最多64字符且指数绝对值不超过30；超出计算可表达范围失败关闭，不截断输入。

Host观测ID由隔离scope及输入/配方SHA生成；模型不能声明可信观测。research_check_quality返回真实quote、value、period、unit和来源绑定，模型在原补查预算内据此完成自己的numeric_claims、notes、coverage与有证据的叙述；不自动替模型填写或消除缺口。原严格验收器保持。

模型可显式调用 `research_report.calculation_evidence(observations, requirement_ids, methods_requirement_ids=[])`，将同一配方四项实际Host观测序列化为sections、notes、numeric_claims和coverage。指标到冻结要求的映射由作者提供，例如 `{"total_return":["r1"],"max_drawdown":["r2"],"terminal_scenario_return":["r3"]}`，方法要求另传 `["r4"]`。每个指标包含独立章节，claim、operand.quote和正文逐字引用观测第一行，方法节引用原换行后的说明，避免行数claim悬空或拼接改写引文。多配方须先选取同一calculation_id的四项；混合来源/配方/输入、重复或缺少指标拒绝。

该纯格式helper不读取文件、不生成可信观测、不写missing/quality/research_accepted，不改变Host检查或409下载门。伪造ID、数值、外来会话观测、缺失需求或真实missing仍不能通过。`missing`仅记录真实未完成/未验证事项；合成数据、未年化等既定范围限制应保留在报告说明，不混作已完成要求的缺口，亦不得以此删除真实缺口。

### 实际业务证据预检查

Host还可从本会话实际完整、严格UTF-8、单个不超过12000字节的允许输入生成`business_observations`。它是原observations路径内的有界适配，不读取报告自写观测，不增加网络/表达式求值/路径能力。封闭支持同一年度百万口径/XBRL行表、CPI Table A明确SA月列及NSA十二月列、完整受支持的FOMC官方声明/实施说明版式及肯定决议、显式公告/生效日、完整可枚举的NIST所选记录与功能标题。歧义、缺列、季度冒充年度、交换表头、重复、未知发布前后文、否定/提案/条件、超长或截断均不产生新可信事实。

每条观测保留源文件完整SHA、原文字符位置与原文、算法/字段/值及当前用户根/会话/任务/冻结合同绑定的ID。金额不猜测美元币种；财务cashflow phase和有符号子项须一致，派生公式封闭；CPI不混用季调/未季调；分数利率转换与日期分开。计数仅表示完整所供摘录内的记录或标题，不是完整框架或组织认证。最多200条、180000字节，不能唯一解析时保持未核验。

`business_evidence(selected_observations, requirement_ids)`与既有CSV格式helper一样，只序列化所选真实Host规范句/方法、全部父来源、notes/coverage及identity claims；需求映射仍由作者提出并接受原Host检查，不写missing/quality。模型可在原一次补查内修正草稿对应事实，不用原文外中文推断冒充可核验结论。跨文件claim遗漏任一父来源会判invalid；评分后原文件SHA变化也判invalid且不返回旧观测。质量检查缓存绑定实际证据context，不能因相同缺口重放旧数值。`research_quality.py`的原精确数值/逐句检查保持，不把新规范化当外部真实性、预测或语义评审认证。

报告资源提供纯 Python helper，不增加信任来源或模型循环：

- `canonical_source(host_sources, identity)` 只接受 Host 的准确 ID 或唯一准确标题，返回规范 id/title 和实际提供的 url/as_of；不把上传文件名拼成 file:ID。Facts、Controls、Timeline 的 source_ref 复用规范 ID。
- `evidence_section(id, heading, text, citations, requirement_ids)` 复制作者提供的原文、完整引用、同节 notes 与 coverage，避免漏掉节内来源；不写 numeric_claims、missing 或通过状态。作者仍须覆盖全部冻结要求。
- `build_numeric_claim(id, section_id, text, period, unit, operation, operands)` 按原精确算术计算 value，并提前拒绝错误操作数数量、期间/单位、同句多数量、舍入冒充精确结果。identity 为一个操作数，difference/ratio/percent_change 为两个，sum 逐项列实际操作数。helper 不读取资料或证明引文真实；Host 始终独立核验实际字节、指标标签及笔记血缘。
- `reconcile_amounts(total, signed_components)` 返回有符号子项合计和真实差额；`rate_difference(before_pct, after_pct)` 分别返回 percentage_points 和 basis_points。它们是底稿计算工具，不能把生成文字当成可信观测。
- `numeric_summary(rows, expected, decimal_places={metric: digits})` 仅用于独立验收器：读取 Summary 首个连续数值表，允许全空尾列，拒绝重复键、公式、布尔、字符串数字、非有限值和带数据的额外列；空行后的说明不能覆盖指标。默认精确比较，只有显式登记的展示位数可使用 ROUND_HALF_UP，且仍接受独立期望精确值。此展示规则不传入 Host，不改变研究质量的精确算术门。

原材料无法提供可核验的期间、单位、唯一数量（例如跨列表格、分数利率或文字计数）时，预检查不能把它们伪装成合格 quote。应保留未核验状态与真实缺口。宏观季调口径需同时读取表头，百分比水平与百分点变动分开；政策工具方向不得无依据扩写；治理建议和 not_assessed 不冒充组织实施证据。真实模型的内容、来源和计算声明仍需独立审查，文件下载 200 不是研究通过。

Delivery先检查当前key；FINAL输出集合或字节变化后重新走原sandbox和发布后字节复验。不变的失败不隐式重试，取消/原生执行证明失败不能靠改文件恢复成功。report-versions只属于历史归档，不满足当前任务格式要求；解析中集合改变保留未验证/incomplete，绝不复用旧通过。


### 受任务绑定的便利投影

prepare_contract使用实际允许上传输入，在会话resources/research_evidence.json原子保存schema_version=1、task_id、contract_sha256、sources、observations；无quality、passed或模型设置，最大256000字节。未知资料可返回空观测。它可再生，不是业务数据迁移；旧会话文件不批量回写。SDK load_business_evidence要求固定合同标识并以相对路径只读，避免原生沙箱getcwd和手抄JSON错误。Host评分始终重读原始输入，不读取此副本；副本中伪造数据不能获得信任。

source_references允许纯规范ID列表，或精确的“规范ID · 准确Host标题 · 定位”；定位不参与身份推断，错误标题/外来ID/file:文件名继续拒绝。定位本身的事实正确性仍需独立审查。Decimal参数的算术结果及claim操作数均序列化为精确字符串，不降低原数量、单位和quote约束。

旧网页记录只有as_of值、没有可追溯出版meta/header证据时，当前只读投影保守返回unknown；有正文header但与旧日期冲突时同样保留unknown。旧索引和原文不回写，此状态不能被当成来源已核验；新读取会保存实际出版证据，未来发布日期继续触发原截止日门。

原交付层与报告格式器共用同一task_id的冻结required_formats；显式UI/能力选择优先，deep无选择时才从用户明确格式文本取默认。上下文和Host投影均读取Store中的同一回执，拒绝错任务和未知格式，不能由模型或传入的交付投影减项。
## 网关静态部署的恢复文件

`apply-ui` 使用 version 2 journal，记录产品、工具、双段受限 Git blob 与项目身份。恢复 pyz 按内容摘要独立命名并携带 Git 模块 manifest；离线恢复重新核验对象与文件身份，旧恢复包拒绝新版事务。原数据/模型保全快照和恢复边界保持，禁止用恢复覆盖业务数据。

模型profile为index.json中的非秘密加法索引，包含公开连接字段、物理账号标识及当前路由，不含Key正文。旧会话绑定legacy身份，新的会话与显式选模研究日程保存profile ID；引用存在时拒绝归档，未知凭据提交持久标记，研究文件/报告/资料不迁移。


2026-10-22 基金NAV入仓：东财基金NAV的有界完整分页响应允许保留三项语义缺口进入既有原生快照；原件、缺口与首次捕获时间不变，无新持久格式。

2026-10-22 iFinD凭据复用：同花顺已有access令牌优先，仅refresh配置才显式交换；权限策略响应不入仓，认证结果不包含令牌/策略原文，数据原件和修订合同保持。

2026-10-23 iFinD历史行情修复：保留cmd_history_quotation原生快照身份，固定供应商出口为history_data；请求体仅包装一层reqBody，不更改快照schema或历史原件。null原值保留，全无值标记partial/history_values_missing，原生完整快照准入仍拒绝该结果。

2026-10-23 新raw历史job、不可变块和canonical metadata冻结required_semantics；块复用须相同合同，旧job无字段读取/重试保持null，不回填旧盘。BusinessQuery默认null保持原fingerprint，选定cn_stock_daily_cny_share_v1使用新指纹；原生SnapshotSeries不接此合同，不能用旧native结果替代规范行。field_dictionary_evidence由静态白名单随原生原件、冻结和export_restore完整保留；旧snapshot字节不改，质量/PIT仍未验证。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](../../research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

2026-10-23：资产行情数值采用A股红涨绿跌，开高低收各自对真实前收比较；涨跌额/幅按正负着色，零、无效及缺失基准保持中性。沿原主题红/绿变量，只给数值上色；历史十字线、日周月与局部报价刷新同步，计算和冻结数据不变。


2026-10-23：chart_preferences可选favorites为0至15个唯一有序封闭ID，indicator_settings为各类有限数值参数；panels扩为0至15类。旧磁盘缺键不写默认值，旧PUT保留新设置，读写深拷贝、保存失败内存回滚。默认面板不变，冻结行情/报告不修改。

## 2026-10-23：披露字段与发布档案

财务原件与公告日/更新时间字段进入既有provider-native冻结包，仍按首次捕获排序；未知历史vintage不提升为PIT。BEA档案复用现有market事实/原件/冻结表，以季度末为业务期、官方发布时刻为available_at、本次时间为ingested_at，并保存两次真实发布的修订。来源schema/单位身份隔离；旧显式包可读。没有新增根目录、表、迁移或正式连接，边界见[MarketStore](../../research-web-market-store.md)。


2026-10-23：v7部署冻结并核对原全账号索引和恢复包；64MiB业务读取绑定保持，部署元数据原上限保持，不重写旧冻结行情、研究证据或偏好。

## 2026-10-23：BaoStock盈利能力来源

BaoStock单报告期盈利能力以独立财务schema/units身份进入原provider-native首次观测快照。原SDK字段/值JSON、报告期和日期精度公布日保留；netProfit/MBRevenue的CNY声明绑定官方文档commit e14bd116745d5540c4eca55d8f0a1970e2d13235及SHA256 06369ec88c16977b2efe295f5a0d576c48d80066144b2f22df10cd909795e8fb。没有新表、数据根或迁移；未知比例/股数和累计口径仍不升级规范事实。

## 2026-10-23：长期研究档案与机会预警

个人 `dossiers/metadata.sqlite3` 惰性初始化，保存修订、证据引用、成果关联、交接与扫描／跟踪元数据；源字节继续留在原会话文件和私有 raw 快照。引用与 retention pin 同事务，`.dossier-retention.lock` 覆盖解析／pin 到 DSH 删除与 Host purge，软删除不解除保全；普通文件路径不绕过 dataset 的授权，MCP 原件逐次复核安装／schema／grant。备份需同时保留 SQLite、pin 和原证据，单独元数据不是原文备份；02／04 图据此补模块与引用边，详见[存储和保全合同](../../research-web-dossiers.md)。

今日发现组合固定Native部署复用既有v4操作员、BirthFence与全账号索引/档案/模型保全，新增closed profile及同一idle内离线零后台任务门；不改变本模块既有运行节点、HTTP/数据schema、Docker/平台执行职责或DSH质量判据。新mode每次首次/恢复均拒绝启用自动化/周报日程、活动或未知执行，不通过启动账号后端取得空闲证明。Mac本机、操作员CI与实际切换/认证页面分别取证，Windows/Linux产品状态保持未执行；详见research-web-gateway-upgrade.md的今日发现组合固定部署。

档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。


新Native恢复包内部manifest增加source，精确绑定原内容寻址artifact_source；version4 journal不增加格式版本。新档案/DISCOVERY/ETF-v2恢复必须保留target、source和pyz摘要一致的完整冻结源，即使旧wheel无档案模块也可复核SQLite/引用/pin；旧格式只用于已有历史模式。

2026-10-23：资产图表周/月顶部读数由已有日线前端聚合获得，所选日线日期与筹码截止日独立保存；不改写历史日线、冻结研究、偏好schema、业务index或任何账号数据格式。

## WGC 月度吨数与研究时点（2026-10-23）

现有 ext_wgc/etf-holdings 与 etf-flows 只开放固定 Monthly/tonnes 四地区投影，分别保存持仓存量和吨数流量；不推导二者差分，不混入价格、美元或其他频率。完整切片与原件、字段、地区身份、月份连续性和单位绑定后才入既有可选研究仓；截断、错列、错日期、全无数值或合同不符拒绝入仓。来源 asOfDate 与参考月不当作公布日期，首次观察与历史 vintage 分开；旧合同缓存跳过，旧回执保留。WGC 聚合区域不同于单只 SPDR GLD，更不同于 A 股个股资金流；未经证明不归并，也不按包装库重复计独立上游。

AKShare 个股资金流 SDK/guest 同一上游，在执行 SDK 前统一拒绝 as_of 与正式 backtest，不以随后元数据的非 PIT 声明替代守卫。宏观、财务、资金流及 WGC 的首次观测修订可按捕获时点重现，不能据今天下载制造过去可得版本。实际验收使用隔离 Host/PG 与独立 Python 子进程重启读回、空库恢复；当前任务报告区分已执行和待执行，不启用正式库、服务、外盘或周报日程。


## KAPSARC / BGS 年度矿产实物量（2026-10-24）

既有 ext_kapsarc/production 在同一有界 deadline 内读取分号 CSV 与固定官方 metadata。只有 dataset/publisher/Public/四字段类型、kilograms 单位及本次记录数全部核实，才将完整导出投影写入原生研究仓；原 country/sub_commodity/year/production 字符串和两份原件均保留，另有 production_kg 数值列。部分、错数、错单位、错原件或未知合同拒绝入仓，不按国家补年、不做 ISO 映射或 kg/tonne 换算。

BGS 经 KAPSARC 转发不是两个独立上游。矿山年产量、WGC 地区月度 ETF 吨数流量、SPDR 单基金持仓属于不同指标/范围/频率，不能因物理单位可换算就合并；首次观察和修订链不等于历史公布 PIT。metadata 修改/处理日期不作为行级披露日，旧说明年份不覆盖实际导出年份；源注释/估算符号缺口保留。新增 projection_scope 元数据随 freeze/restore 保存，旧快照不补造该字段。

该扩展沿既有 Host/DataHub/Provider/可选研究仓拓扑，无新服务、路由、表、依赖或执行引擎，原图仍准确。只做独立进程和 owned socket-only PG 有界验收、原三CI与同候选Mac安装，不配置正式库、更新常驻服务或操作外盘。


## 2026-10-24：现金流财务比率

既有 BaoStock 公开 worker 增加 `financials` 的 `statements=["cash_flow"]`、单证券及单季度末请求，绑定 `quarterly_cash_flow_ratios` 与独立 `baostock-quarterly-cash-flow-v1`。七项原生比例保留空值，unit/currency=None、scale=unverified；累计/单季、集团/本行口径未知，不能当作现金金额或证券交易资金流。原件重解析结果、行、字段、固定字典哈希和声明完全一致才入原可选研究仓。

披露日保留自然日精度；first_observed、历史PIT和正式回测资格分开，as_of/backtest在公开worker前拒绝。来源隔离、当前授权、旧盈利能力合同及快照兼容不变；没有新依赖、HTTP路由、服务、正式库配置或外盘迁移。真实验证与最终候选证据见[任务报告](../../../.ai/reports/2026-10-24-finance-flows-warehouse.md)。


2026-10-24：原始资讯沿同一discovery_evidence存储来源归档，不伪造event_id；news_id/源安全URL/正文指纹与显式归档地址关联进入同一不可变bundle。来源cache状态保存在冻结来源元数据，不作为内容新颖性；旧事件上下文/manifest不迁移。raw批准范围锁进现有Automation定义，GET仅有限内存，无新数据库。

## 2026-10-24：公开代理策略与原件绑定v2

匿名AK public worker在既有独立子进程中禁止requests继承系统/环境代理和netrc，清空该session及调用代理；保留4秒网络和12秒进程上限，不修改宿主或系统设置、账号SDK或TLS验证。系统最小环境并不能自动排除macOS系统代理。

中国宏观及新浪利润表的v2来源合同将原件重解析结果与完整行、字段、单位/语义、来源URL、总数、分页和参考时间逐项绑定。GDP保持年内累计/累计同比，单位仍未知，不按字段名猜亿元或百分数，也不与BEA单季QoQ SAAR归并。新浪有限snapshot和未知金额尺度、币种/累计口径、自然日披露精度保持；first_observed不等于历史PIT。旧缓存不冒充v2，旧call_id和冻结证据按原义保留。

实际取数、默认Host入仓、PG重启后的独立进程读回、第二空库恢复及最终候选验收分别见[本轮报告](../../../.ai/reports/2026-10-24-proxy-pit-warehouse.md)。不启用正式库，不部署现有服务或迁移外盘，无新增依赖。


## 2026-10-24：Git pending 收尾恢复

Git管理面新增 closeout-recover：默认预览不fetch；执行绑定预览、v2备份实际恢复、原引用审计/完整性及资源预算，追加epoch而保留原pending证明。只处理原证明/备份覆盖的特定Codex树快照消失，未知删除仍拒绝。不新增产品服务、HTTP、依赖、研究引擎或租户权限，常驻活动任务门不变。 Python revalidate只观察退休目录/剩余任务对象，并经原ManagedCaches检查20GiB合计预算，不重放目录或卷删除；实际恢复、CI和Mac安装另证，Windows/Linux原生仍交接对应设备。步骤见AGENT_WORKFLOW的pending finalization重新核验。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

## 2026-10-24：参考证据合同（宏观／新浪v3、资金流v2）

原SDK四案请求在接收响应头前关闭，仍未恢复；没有用改参数、换客户端或后备成功冒充原端点修好。自然失败现在保留有限error_code，资金流尝试链必须存在且精确验证，旧档按原义可读。

GDP v3依据已固定SHA的东财页面脚本字段映射和统计局方法，把四项累计金额标CNY_100million／现价、四项累计同比标percent／可比价；保持年内累计，不推导单季QoQ SAAR。此前v2“GDP单位未知”的段落为当时历史状态，未回写旧快照。

新浪v3只对600600.SH／2025-06-30／合并期末／CNY的营业收入与集团净利润两格，按原件页5（印刷页4）及精确十进制字符串／整数哈希附加参考匹配。float、bool、别股／别期／别项及值修订不获得认证；原data和全局单位不变，未匹配时单位及basis均未知。供应商日期和发行人发布声称分开，冲突不覆盖；PDF历史版本未知，PIT／正式回测始终false。冻结包保留供应商原件和引用元数据，外部参考原件随单独证据包迁移。

实现及逐阶段实际结果见[本轮报告](../../../.ai/reports/2026-10-24-origin-reference-evidence.md)。不改现有服务、正式库、系统代理、凭据或外盘，无新依赖／付费。


## 2026-10-25：月度宏观与限定财务参考扩围

宏观v4通过固定东财页面实际引用的CPI/PMI/货币供应量脚本绑定字段定义：仅明确变化率为percent，CPI当月／累计指数的基期仍未知，PMI水平不冒充百分点变化；M2/M1/M0数量亿元和月末存量分别声明。央行原件记录M1自2025-01调整并回溯2024年，供应商采用的修订版本未证明，不自动跨年拼接。统计局2025-09 CPI页声称次月公布，只作时点差异示例，不给当前API值回填历史可得时间。

Bao盈利能力v2以保存的SDK原始字符串重建行、字段、固定元数据与引用，伪造或错原件拒入仓。仅600000.SH／2026H1两格与已归档集团半年报的百万元换元值精确匹配，附集团累计／非归母说明；其他证券、期间、比例或修订值不外推。两源分别入仓，首次观察／历史PIT及正式回测限制保持。旧schema缓存跳过，旧显式冻结可读，无新服务、表、HTTP或依赖，原架构图仍准确。外部定义/PDF原件由独立证据包归档，数值冻结保留引用元数据。SDK原端点交叉路由仍失败，不能以后备成功冒充修复。


## 2026-10-25：NYFed SOFRAI 专用v3

NYFed rates单独使用nyfed-rates-native-v3，Treasury/WorldBank保留official-numeric-v2。官方API Schema原件将SOFRAI与四个数值字段绑定；三个30/90/180日历日均值为ACT/360年化复合百分率，营业日复利、非营业日按前营业日利率单利，发布五位小数。指数为无量纲累计因子，2018-04-02基准1、发布八位；不按百分率解释，也不从已舍入指数重建原均值。

官方首次正式发布2020-03-02与2018指数基准分开；SOFRAI在自身value date发布，普通隔夜SOFR在其value date下一营业日发布。约08:00ET后发布及约14:30ET同日修订只是规则，不证明任一历史API记录的真实可得瞬时或vintage；revisionIndicator保留供应商原字符串。当前捕获仍first_observed、非历史PIT/正式回测不可用。

生产和入仓共享严格JSON原件投影与固定字段/依据；拒绝重复键、错误类型/日期/字段scope、深层递归、超限、被篡改的行/字段/元数据/来源，拒绝时保留已有好版本。源数值不重算；只有NYFed旧v2缓存失效，旧显式证据保留。五份官方HTML/YAML原件随私有证据归档，引用元数据随原生冻结/恢复保存；未新增表、HTTP、服务、依赖或执行引擎，原拓扑仍准确。

区间统计只读取当前账号已载入的同版本日线，日期选区与浮窗位置保存在页面生命周期中；不产生数据集、修改旧manifest或持久化原始行情。区间内部扫描、字段缺值与单位证据分别校验，缺证不回填，原DataHub与冻结文件边界保持。

## 2026-10-28：T3组合包集成边界

source-selection preview只在内存，freeze重算摘要后发布inputs/source-selections/<id>.json及私有intent，再走原handoff。选择文件不是retention holder，lineage持久化后才保护源。C2及owned-method副本绑定来源/目标会话、原hash、locator与闭包，不得转作上传或Claw file alias；pack receipt/full-result/manifest逐件读回，128行预览不代表全量。

## 专业协作接入边界（2026-10-28）

私有协作回调复用DataHub控制密钥及原scope；public-data仅导出既有有界JSON读取器。数据来源、Broker、SDK取消、研究仓和原件冻结拓扑不变。

service.send新增显式specialist分支，模型调度仍由DSH执行；Automation保留原独立准入和日程，不自动开启协作或追加模型调用。

专项质量门在原quality_result之后保留否决；新增账本位于账号私有根而非outputs，报告正文、导出版本和规范文件仍归原交付链。

固定specialist-control回调加入已有租户callback名单，沿账号独立Host/Store/DSH与私有密钥；普通用户不能伪造原生终态，网关和账号根隔离拓扑保持。

完整合同见 `docs/research-web-specialists.md`；源码、离线合同、真实模型与现场部署分别验收。

## 共享恢复及源路径维护（2026-10-29）

新增维护入口只预览/转移真实资格、盘点源仓库及显式归档已死owner锁；业务index与控制metadata分别有界。新主仓库仅准备，原Host/DSH、安装根、端口、账号根和原恢复事务保持，未切服务。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

绑定元数据独立16 KiB写前检查与读取上限保持一致；超限拒绝新写入。网络操作与原件／范围／证据发布全过程纳入既有resident admission，维护冻结不能在资料操作尚在进行时把它当作空闲；原retention锁、原子发布、未知staging保护与64 MiB保全门保持。

仅服务 Host 维持原数据目录和资料冻结协议。既有 MCP 严格读取只访问已批准原件及快照，冷启动仍要求普通认证账户入口。

WeKnora OAuth 授权独立绑定账户和所选原件摘要，冻结读取继续使用既有后端校验。

仅服务主账号读写的是原绑定数据根。存在影子目录、原端口变化或租约失效时拒绝接管。

AlphaDesk 回合正文与事件写入账号会话下的 `.control/qa.json`。冻结快照、上传和报告仍由原会话目录及摘要校验约束。

2026-11-26 列表键盘导航去重：`list-keynav.mjs` 统一了「Home/End 跳到两端、方向键步进并回卷」规则，能力类型 tab 与 MCP 子视图 tab 已迁移。各自原有的边缘语义（未知值钉在 0 的行为）保持不变，方向键、Home、End 的落点与原实现逐项等价。

2026-11-26 列表键盘导航收尾：资产搜索下拉的垂直导航与发现抽屉的 Tab 焦点陷阱改为调用共享工具（`list-keynav.mjs`、`focus-trap.mjs`），键位落点与原实现逐项等价，本模块的业务逻辑、数据与接口未变。

2026-11-27 九业务工具真实取数复核：天软`search_assets`中文名检索改由同一账号目录因子表一次批量解析（全市场5581只约1.8秒），不再只匹配代码而拒绝中文；`trading_calendar`把天软只返回的开市日展开为区间内每日`is_trading_day`判定；新增天软`index_data`只取最新指数快照并复核代码身份，`IMPLEMENTED_BINDINGS`同步登记。天软十大股东历史期存在第11–13名（2002年前披露格式），只取最新报告期前10名，部分历史期不再使整表失败。`market_activity`在`auto`下未探测的Wind后移，避免可用性检查启动Excel耗尽共享预算；Wind未探测即短路为`wind_not_logged_in`而不进入执行。akshare资金流SDK偶发继承失效系统代理时旁路代理并在失败后回退同源 guest 端点（其15字段顺序已按真实响应校正）。以上仅证明所列参数的单次真实调用，不表示来源全部能力或全市场覆盖通过。

2026-11-27 OpenBB 固定美股日线 Provider 只增加有界子进程外部读取与会话内源限定快照，未改变 `provider-native-snapshot-v1`、原件、manifest 或冻结文件布局。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 2 边界复核 -->
2026-11-30 DataHub Phase 2 仅在既有 Wind 七域业务工具 `get_economic_series` 扩展声明式宏观序列路由表，新增 `us_dff`/`us_dgs10`/`us_cpi`/`us_unrate` 复用既有 `ext_fred` 官方公开 CSV 入口与冻结快照链；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase2-macro.md`。

<!-- 2026-11-30 DataHub Phase 3 边界复核 -->
2026-11-30 DataHub Phase 3 在 `get_stock_kline` / `get_stock_financials` 接入显式 `.US` 美股（路由至既有 `openbb` 适配器），并在 `rwb.data.configured` 下从 `tools/list` 收口隐藏旧 raw 取数入口 `rwb_datahub_query` 与 `rwb_datahub_business_query`；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase3-openbb-convergence.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

<!-- 2026-12-02 七域全量统一与文件读取边界复核 -->
2026-12-02 DataHub 扩展 `providers_intel.py`、`providers_event_sources.py`、`providers_fund.py`、`providers_bond.py` 与 `providers_analytics.py`，新增系统只读文件与导出入口 `/api/research/data/system/{scope_key}/datasets/{did}/files/{name}` 与 `/api/research/data/system/{scope_key}/{did}/export`，并将全市场与情报读取统一到账号与系统级 DataHub 快照链；未改变既有存储结构、凭据隔离与运行拓扑，详见 `.ai/reports/2026-12-02-datahub-docs-unification.md`。

## WorkDisk 本地数据存储布局与七域契约收敛（2026-12-03）

`app/research_web/local_store/` 管理外部 WorkDisk（默认 `/Volumes/WorkDisk/Data/RWB/market-data`）的分年/分月 SQLite 分区（`partitions/market_bars/`、`partitions/financials/`、`partitions/macro_edb/`、`partitions/text_kb/`）、内容寻址 zlib 压缩原始载荷（`originals/<aa>/<sha256>.zlib`）与目录元数据（`catalog.sqlite3`、`.rwb-market-data-manifest.json`）。所有写操作校验 WorkDisk APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51`、拒绝符号链接并受 `.rwb-market-data.lock`（POSIX `flock`）保护；周期增量同步仅在 `RWB_LOCAL_DATA_SYNC_ENABLED=1` 或显式注入时复用既有 `APScheduler` 注册 `local-data-sync` 任务，并在 `ResearchService.close()` 中排空移除。详述见 [WorkDisk 本地存储合同](../../research-web-local-data-store.md)。

<!-- 2026-12-03 UI Phase 2 存储与控制态边界复核 -->
2026-12-03 Research Web UI Phase 2 仅在既有持久化边界内扩展四项受控记录，不新增数据库表或外部存储服务：（1）`Store` 在账号 `index.json` 新增 `appearance` 偏好对象（含 7 项闭合枚举字段、`customized` 与 `updated_at`，原子锁写且多用户按账号根隔离）；（2）`DeliveryChannelStore` 在原渠道存储与系统 keyring 上保留有界幂等删除/测试回执（坏/缺失密钥不阻断删除且按 digest 脱敏记日志）；（3）`DataHub` 在内存 `authorization_checks["ext_finance_mcp"]` 保存与 `source_configuration_digest` 绑定的在线握手状态（不落盘或轮换 `api_key`）；（4）多用户 `private_pool` 在内存记录受控非主账号的 `discovery_tracking_paused` / `discovery_restoration` 状态，不触碰常驻 `3081/8088` 与账号业务数据。详见 `.ai/reports/2026-12-03-research-web-ui-phase2.md`。

<!-- 2026-12-03 DataHub Phase 1 契约归位与四态可用性复核 -->
2026-12-03 Phase 1 将 7 域 52 工具业务契约权威由 `mcp_facade/` 迁回 `app/research_web/datahub/{domains,task_contracts,public_data}.py`（`mcp_facade/{domains,task_contracts}.py` 与 `mcp_facade/backend.py` 仅保留薄重导出，`datahub/` 内部零反向导入 `mcp_facade/`），并在 `task_contracts.py` 与 `domains.py` 基于 `IMPLEMENTED_BINDINGS` 和 `DIRECT_CAPABILITY_ROUTES` 自动派生每项工具的四态可用性（`available` 35、`credential_required` 11、`qa_only` 5、`planned` 1）与真实域状态（`bond_data`、`analytics_data` 为 `credential_required`，其余 5 域为 `available`）。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：核对新增数据源与大结果落盘摘要均遵循冻结快照与单文件体积上限约束，`llm_wiki` 采用纯 Markdown 增量库。**

> **2026-12-04（ext_gjresearch 实盘校准）：providers_gjresearch.py 新增 capability_describe 动态 capability_version 缓存与重刷、data.table_detail 公开字段自动解析缓存、payload.result 解包及 321 表真实期货/宏观表名对齐，已于 macOS 本机实测验证。**

<!-- sync-note 2026-12-07: 连接器 63 工具文档与在线调试、69 个公开内置技能（含 6 产业 Agent 专属技能）、Inbound MCP 只读技能发现（list_skills/get_skill_guide）、工具路由优先级与进程内最近调用遥测、Harness 多视角组合、设置中心「历史归档」（#/settings/legacy）及自选分组管理接口已同步核对。 -->
<!-- sync-note 2026-12-10: DataHub 业务工具体系收敛为 10 域 47 规范工具（移除全部 qa_only/planned 占位），接入华源金工 MySQL、国盛金工 GSDatabase 与知丘 31 数据集多账号池，同步更新运行时 schema、Skills、文档中心 `reference-datahub-tools` 及客户端工具名引用，架构拓扑保持不变。 -->
<!-- sync-note 2026-12-13: `mcp_api_tokens` 表补充只读遥测列 `last_client_hint` 与 `last_harness_at`；统一财经日历新增 `calendar_sources.py` 多源抓取适配及账户级书签/自定义事件存储，均沿用既有账户数据目录隔离边界。 -->
<!-- sync-note 2026-12-13-track-c-p1: `llm_wiki` V2 实体知识库落盘于 WorkDisk `/Volumes/WorkDisk/Data/RWB/research-wiki/`（写前核验 APFS Volume UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51`），采用 2 层浅目录（`00-intake/`–`06-methodology/`）、`00-intake/snapshots/` 不可变 `Regime_Shift` 快照、`00-intake/sources/` 轻量溯源卡（只读引用源 PDF 路径，严禁拷贝原件）及 `wiki_index.sqlite`（`nodes` / `edges` / `applied_atoms` + FTS5 倒排表，重建原子替换）。 -->

<!-- sync-note 2026-12-13-track-d: WorkDisk 研究湖新增并原子刷新 `quant_factor_catalog`、`quant_factor_values`、`framework_backtest_ledgers`、`macro_allocation_signals` 与 `trade_decision_journal`（全部受 APFS UUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` 与 `lake_write_lock` 保护，无 WorkDisk 时遵循 `RWB_RESEARCH_LAKE_ROOT` 降级隔离）；WorkDisk Wiki 同步写入 `06-methodology/quant-papers/`、`06-methodology/classic-books-pit-audit.md` 并幂等增补 31 篇 `03-industries/ind_sw1_*.md`。 -->

### 日历书签和事件查询

日历用户状态从 `bookmarks` 字典的键读取事件 ID，非字典输入按空书签处理。事件仓储的 SQL 文本匹配继续使用 SQLAlchemy 的 `cast(payload, Text)`，与 Python 侧的类型标注分开。两者均沿用已有持久化格式。

港美个股的行情来源取自当前报价或日线元数据，浏览器不把它写回自选文件。

## 统一 PIT 研究湖多资产覆盖与读路径收口（2026-12-19）

闲置的早期 `/Volumes/WorkDisk/Data/RWB/market-data` 已退役；WorkDisk 唯一主写库统一收口至 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3`。`research_engine/ingest/multi_asset_sync.py` 补充了 A 股断档回补与复权因子、16 个国内期货主连、上金所/FRED 现货、7 个国际商品、全市场 A 股 ETF/净值、在市可转债及全市场港美股日更；`app/research_web/local_store/reader.py` 直接只读同一研究湖表覆盖上述全部品类。

<!-- sync-note 2026-12-21-reports-studio: `report-workflows/runs/<run_id>/preview_cache/` 缓存按 revision 键控的 LibreOffice PDF 与 144 DPI 分页图（Fontconfig 临时配置仅置于系统临时目录，不向 `runs/` 写入符号链接）；外部 Agent 配置存于 `report-agents.json`，敏感凭据独立存为 `0600` 权限文件。 -->

固定报告在原运行记录保存 `claim_grant` 和按 `submission_id` 索引的接收摘要，公开运行详情省略这两项。分块追加和摘要登记共用目录锁。

更正证据快照由 Host 按主体、运行、定稿 SHA-256、原审批摘要及更正标识读取。`evidence_id` 指向不可变快照，判定函数不另存副本。

## 数据复核与投递记录

- DataHub 在截止时点核验日线原始记录和投影。服务端若启用 `bind_reference`，签发时须提供参考记录，复核时还要验证同一截止时点的两份证据及当前授权。最新版本不能替代原绑定。
- WeKnora 读取分块或原文后再次查询文档元数据。停用或权限撤销时拒绝使用，只有元数据查询返回 404 才确认删除。重解析或删除前的观测仅供历史追溯。
- 报告投递的 `Idempotency-Key` 与上传时的 `submission_id` 分开处理。`report-delivery-plans/plans.json` 原子保存键摘要、请求指纹和执行记录，运行状态和审计另写。模拟的 `delivered` 不代表渠道已送达，详见[投递登记契约](../../delivery-submission.md)。
- 自动化按配置版本读取渠道凭据。旧固定账号仍可读，更新配置后若降级，须迁移或重新配置。已受理目标不重发，结果未知时按原尝试核实，无法确认则转人工。生产环境的回执查询和人工入口仍需接入。

## 团队项目交接

团队交接由 Host 指定受保护的共享 SQLite 文件。`decisions` 按团队、项目、事项种类、对象与版本构成的键和修订号追加事件。同一修订只能提交一次，原作者与接手人分开记录。

## DataHub PIT 湖与外部取数统一门面（2026-12-25）

非 DataHub 业务模块（`mcp_facade/pit_research_bridge.py`、`logic/pit_bridge.py`、`pit_cockpit_routes.py`、`calendar_sources.py`、`calendar_insights.py`、`market_brief.py`、`discovery/news_center.py`、`report_workflows/{periodic_refresh,research_sources}.py`）统一经 `app/research_web/datahub/pit_facade.py` 只读访问本地 PIT 湖与受限日历公开源（非主租户显式拒绝外部直连），`discovery/service.py` 改走 DataHub `execute_registered_feed` 门面，`report_studio.py` 改走 DataHub 注册工具 `execute_tool` 门面；`docs/architecture/research-web/layer-boundaries.json` 新增 `web_no_direct_pit_lake_bypass`（hard_deny）与 `web_no_direct_market_store_bypass`（ratchet）由 `scripts/check_layer_boundaries.py` 强制校验。

> **2026-12-25 V3-M1 去内置化**：移除 `services/hot/` 本地子进程存储与 `qa_assets.py` 分发资产；`purge_legacy_builtin_sessions()` 仅删除老内置聊天会话行与孤立旧会话目录，严格保护外置 Harness 会话、`data_only`/`mcp_data_grant_id`、私有知识库、研报库与凭据。
