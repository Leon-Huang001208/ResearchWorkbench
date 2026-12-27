# 安全边界与验证方法

> **2026-12-25 P0 Batch 4 观察池重放、情报复核与 PIT 选股安全边界**：`strategy_experiments.py` 对携带 `parameters.watchlist_execution_id` 的创建与修订执行市场权威重放（`purpose="experiment"`、恒定时间 `execution_id`/`actor_id`/`member_version` 比对与样本身份防冒充）并在锁内落盘前二次复核撤权，缺失解析器 fail-closed 返回 503；`logic/{discovery_claims,adjudication,service,storage}.py` 对 `intel_` 主张条件检查与人工复核实施先账号写锁后 SQLite 事务的 `condition_guard`、PIT 取数版本/单调 `check_seq` 防并发乱序覆盖，以及失效关联待复核观察的 `decision=archive_invalid` 归档退出；`multiuser/watchlist_pit.py` 仅从已冻结团队执行（`freeze=False`）执行首次写入胜出的个股 PIT 选择与恢复，拒绝同 `execution_id` 选股漂移、数据集/作用域漂移、最新/部分回退及读中撤权。

验证知识库撤权时，在远端请求返回前收回会话资料权限或停用同步，确认没有新命中、固定副本或冻结记录。验证历史事实时，分别撤回采集与验证权限，检查任一拒绝都无法复用较早的通过回执。

计划的 `owner` 仅作标签，实验访问权取自当前请求。恢复时重新检查会话、任务附件来源链与实验版本。知识库的摘录读取和原件下载分别验证当前上游权限。留存预览要求管理员及唯一匹配的页面身份，在读取前后复核同一会话、账号、角色和强制改密状态。清单越权返回 403，禁止回退到配额缓存。

仅主管理员的受管主租户服务可经网关访问报告草稿交接的四个方法和路径组合。当租户池（`pool.service_only` 或 `pool.config.service_only`）或后端处于 `service_only=True` 模式，或后端携带租户密钥（`backend.key` 非空）时，网关均强制走受管桥接校验 `backend.key` 与 `backend.service_only`，向租户发送一次性请求号，后端以实例密钥和独立挑战通过回环接口复核原会话与执行快照；网关收齐正文、关闭响应并释放写入票据后再次核验主账号、角色、强制改密和实例密钥，单独持有密钥或自报角色均不放行。仅当网关处于无密钥的单主本机常驻直连模式（`pool_service_only=False`、`backend.service_only=False` 且 `backend.key==""`，例如 Mac mini 常驻主实例绑定）时，非主成员与次级管理员仍在网关处以 403 `primary_administrator_required` 拒绝，仅经认证的主管理员可直通转发至本机回环后端；后端 `resolve_request_principal` 对非法 `RWB_TENANT_MODE`（非 `""`/`"0"`/`"1"`）、空 `request.state.user.id`、非可调用或返回拒绝的 `report_principal_resolver` 以及任一租户绑定环境变量（`RWB_TENANT_USER`/`RWB_TENANT_PRIMARY`/`RWB_TENANT_SERVICE_ONLY`/`RWB_TENANT_GATEWAY_KEY_FILE`）或 `research.service_only=True` 一律 fail-closed 返回 403 `handoff_identity_required`，仅在严格单主本机常驻场景解析为 `local_resident`，且 `upload_principal` 与受控交付守卫（`_guard_editor_preview`、`_verify_origin`、`_controlled_pdf`）均显式拒绝合成 `local_resident` 身份。正文与历史复用重新检查来源。详见[交接边界](../../research-web-report-handoff.md)。

用工具声明与发布版相反的草稿验证准入。覆盖仅后续步骤需要工具、仅顶层需要工具和无工具三种工作流。拒绝时检查模型调用次数为零、无新回执且未创建能力快照。

管理员预览在读取前后复核会话。回归覆盖读取期间退出、来源撤权后普通报告详情与列表隐藏引用、引用改绑后拒绝应用旧分析。

诊断拒绝匿名、普通账号及页面身份错配请求，退出登录后立即失效。研究资料复用须重验当前知识库访问权和来源版本。授权回调取消向上传播，常规异常按拒绝处理。


迁移预检只读取清单和声明的普通文件，逐层打开目录并拒绝跟随符号链接。用合成样本验证路径、时间和授权缺口，证据完整仍须业务方核准用途。

项目委托从个人令牌注入授权标识。外部请求不可自选连接，领取时仅提供选定版本，不含对话全文或其他项目文件。内部方法和网页原件不可作为普通附件传递。人工核验绑定提交版本，外部重复提交仅重放原收件回执。离线测试覆盖停用令牌、跨连接拒绝与回执冲突。

局部改稿要求主管理员在编辑器中选择个人连接和具体段落。网关从通过验证的 PAT 读取连接 ID，拒绝外部参数指定连接、文件或段落。取稿和回写要求主管理员本机后端的同源回环请求，并校验网关注入的 `X-RWB-Report-Grant`。普通网页代理会过滤该请求头。验收需覆盖其他用户、同用户其他连接、取消、过期版本、重复返回、送审及定稿。Webhook 由服务端按项目已配置的地址单次发送。用地址摘要核对作者所选目标，禁用重定向。网络请求期间释放目录锁，返回后重新核对任务和文件版本。

检查业务工具参数文档时，将 `business_fields` 中每个字段的手册类型与 Schema 的单一类型或 `oneOf` 类型集合比较。允许 `null` 不代表免除工具授权或其他参数约束。

用 `test_secondary_tenant_unconfigured_bridge_is_offline` 检查内部调用无权限时返回 403。已获授权的非主租户缺少必需的数据桥时返回 503 `local_data_bridge_offline`，不调用宿主适配器，也不透出底层异常。

常驻预检发现 PID 缺失、不可访问或进程列表无效时会阻止首次停服。活跃 PID 可能已被复用，不能据此认定进程归属或清除记录。即使记录来自上次开机，进程缺失仍可能阻断切换，只有网关既有的跨开机校验流程可归档符合条件的记录。跨重启 `recover` 刷新 `server/resident.json` 绑定设备号时，严格校验 `lstat()` 非符号链接、`S_ISDIR`、`st_uid == os.getuid()`、`resolve() == absolute()` 且 `st_ino` 严格相等；任一不符均拒绝刷新保持 fail-closed，由 `test_restore_snapshot_refreshes_st_dev_across_reboot_only_when_inode_matches` 回归验证。

运行 `research_web_public_data.test.mjs` 检查指数成分越界分页零 HTTP、有效日期仅进入业务参数、回测缺少独立时点时拒绝。

用 `test_consensus_expect_requires_a_resolvable_stock_code` 核对港美股拒绝、代码与后缀冲突、显式证券和关键词冲突。通过参数校验仍需验证来源授权。

指数查询沿用账户授权，不能用本机 Wind MCP 替代用户授权。OpenBB 仅接受固定指数与基金的配对，不允许传网址或凭据。

> **2026-12-17 资产搜索**　资产搜索的 `market` 和 `asset_type` 不授予数据源权限。用 `tests/research_web/test_api_parameter_docs.py` 核对搜索和事件路由各自的市场枚举、参数说明完整性及重复生成的稳定性。行情和财务权限另行核验。

> **2026-12-17 场景二 Windows 原生启动安全边界**：`research_workbench_entrypoint/_win_acl.py`（纯 stdlib `ctypes`）在 Windows 上对私有目录/文件实施 fail-closed NTFS ACL 校验与保护：以 `FILE_FLAG_OPEN_REPARSE_POINT` 句柄配合 `GetFileInformationByHandle` 核对类型、非重解析点、普通文件硬链接数 `== 1` 及 `(st_dev, st_ino)` 身份防 TOCTOU，核验 Owner SID 属于当前进程 `{TokenUser, TokenOwner}`，拒绝 NULL DACL、未知 ACE 类型及 `{TokenUser, SYSTEM, Administrators}` 之外的非 inherit-only 受托人，并在调用 `SetSecurityInfo(..., PROTECTED_DACL_SECURITY_INFORMATION, ...)` 前先校验 Owner。`runtime_mode.py`、`runtime_endpoints.py`、`control_origin.py`、`datahub/security.py`、`service_manager.py` 与 `setup_web.py` 接入该原生校验（非 POSIX/nt 平台仍 fail-closed）；`launch_runtime.py`、`model-credentials.mjs` 与 `research-tools.mjs` 在 Windows 上使用最小化白名单 OS 环境变量（零环境秘密透传）；`public-data.mjs`、`hot-model.mjs`、`plugins.mjs` 仅在非 `win32` 执行 POSIX `getuid`/mode 位检查且保持 Windows 目录/文件私有化与符号链接拒绝；Windows `model_system_storage`（`model_credential_backend_unavailable`）、研究沙箱（`research_sandbox_unsupported`）与 Windows Docker（`docker_credentials_acl_unverified`）边界维持不变。`multiuser/data_bridge.py` 修复 `start-windows.bat` 批处理括号块与 PowerShell `Start-Process` 传参，未改变 PAT 鉴权或单用户桥接隔离边界。

> **2026-12-17 统一数据源 Zero-Server-Secret 本机桥接安全边界**：普通用户经 `PUT/DELETE /api/server/data-bridge/sources/{source_id}/configuration` 与 `POST /api/server/data-bridge/sources/{source_id}/probe` 管理商业数据源时，网关设置 `Cache-Control: no-store` 与 `_PendingJob.ephemeral_secret=True`，在任务交接、完成、取消或超时时立即清零请求载荷中的密钥字段（绝不落盘、不入 SQLite、不进日志，且不唤醒租户后端、不继承管理员凭据）；本机 `rwb_data_bridge.py` v2.5.0 将凭据写入 `~/.rwb-bridge/connections/<canonical>.json`（POSIX `0o700`/`0o600` + `O_NOFOLLOW`，Windows 标准库 `ctypes` `advapi32` `SetSecurityInfo(..., WRITE_DAC | READ_CONTROL)` 受保护 DACL）；客户端离线返回 `409 local_data_bridge_offline`，低于 v2.5 返回 `409 bridge_upgrade_required`。

> **2026-12-17 安装镜像与跨平台锁安全校验**：`scripts/setup_web.py` 的 `--pip-index-url` 强制校验无凭据/无 query/无 fragment 的 `https://` URL，失败关闭返回 `pip_index_url_invalid`，且始终强制 `--require-hashes` 锁文件 SHA256 校验，拒绝 `http://`、`file://` 及 Docker 模式传参；`workdisk.py` 与 `pit_cockpit_routes.py` 跨平台文件锁均在打开前拒绝 symlink 并传递 `getattr(os, "O_NOFOLLOW", 0)`，`multiuser/runtime.py` 在非 POSIX 平台显式返回 `runtime_platform_unsupported`。

## 历史回放的授权检查

以两名合成账户、两座标记不同的临时库检查 Web 和 Harness。除业务标记外，核对实际打开位置与只读模式。缺库、目录越界、异常链接、后端失效和 `service_only` 拒绝场景须确认未改读主库。重开报告时另查原报告与所有来源的当前授权，撤权后不得展示原文或读取数据库。

**[个股估值试点](04-api.md#多用户个股估值)** 的验收要同时检查调用者与收件人。用三个不同的合成来源先验证主账户计数器确实增加，再归零并验证普通账户读取共享值和查询本人来源均不新增主账户调用。同账户重新登录也不能接收旧任务。双窗口分别在结果已显示和仍在等待时换号或退出，核对旧值立即清空、迟到结果丢弃，恢复页面只会读取共享记录。再禁用广播通道复测，并核对跨页通知不携带身份、会话标识或结果。登录失败应保留原会话，成功换号仅注销被替换的浏览器会话，另一设备应可继续使用。助手发出前裁剪字段，网关校验字段、时效、错误及附加内容。对成功、超时、撤权和迟到路径，先用已知写入证明标记探测有效，再查存储调用、文件、数据库、日志及重启后的可取回性。真实厂商权限、代理缓冲和浏览器持久存储需分别取证。

### 估值试点的撤权与容量

先验证默认网关无法派发个人估值。分别在领取、确认和交付前撤回试点授权，重新批准同一令牌也不能让旧任务继续。核对旧助手仍能领取原有普通任务，个人任务未确认不得交付。用独立的已知写入检查日志、文件、SQLite 与存储调用的探测能力，再重启进程，确认旧会话和任务都无法取回结果。真实开放前还需核实数据集、字段、日期、用户范围、来源许可和代理留存策略。

在完整请求体之后分别于执行确认前、后注入 ASGI `http.disconnect`，保持处理协程运行。检查网关以 499 结束原请求，旧任务再次确认或上交返回 404，原响应没有个人标记。另测直接取消协程。仅撤回试点许可时，已确认的助手若抢在任务清理前上交，可能收到 200 收讫。网关短暂处理裁剪后的载荷，向页面返回前须复核授权，失效则返回 403。清理后上交返回 404。确认后不保证免扣费。

隔离回归通过后，在 macOS 测试环境从仓库根目录运行 `python -B -m scripts.benchmark_valuation_gateway --rounds 3`。在单个进程中先测管理员独用，再分别加入 1、2、4 名合成用户读取共享或查询本人来源。工具只使用临时目录与进程内 ASGI 请求，不接受外部目标。检查管理员计数正对照、共享零回源、个人调用归属、过限零新增调用。发生错误即停，保留失败类别。

按场景比较管理员及普通请求延迟、失败和桥队列。每档只运行 1 至 3 轮，分位值仅作样本描述。RSS 是进程累计峰值，块操作数无法换算磁盘等待时间，磁盘等待记作 `NOT_RUN`。结果不覆盖浏览器、真实网络或厂商延迟，不能据此承诺生产并发容量。

> **2026-12-13 Track C Phase C2 摄入、凭据与 PIT 安全边界**：`intake_pipeline.py` 严禁硬编码外部 Bot 凭据，飞书 Token 校验采用 `hmac.compare_digest` 恒定时间比对，微信合法导出强制标定 `source_tier="social"`（禁止引作财务定数），外部 Bot 通道保持 `MANUAL_REQUIRED`；`chart_spec_extractor.py` 对大批量 L2 LLM 精读默认硬锁（`allow_l2_llm=False`）；`xhs_auditor.py` 严格隔离无日期帖并标定 20 个 `crawl_gap` 月；WorkDisk 写入持续校验固定 APFS UUID 且零原件 PDF 拷贝；`quant_audit/gate.py` R9 联动校验 Option-A 湖健康度。

> **2026-12-11 全数据源本机桥接隔离边界**：网关托管每用户内存态长轮询中枢 `multiuser/data_bridge.py`（`/api/server/data-bridge/{poll,result,disconnect,status}` 仅认个人可吊销 Bearer PAT，`/api/server/internal/data-bridge/{status,query}` 仅认 `X-RWB-Tenant-User` + `verify_tenant_key()` 恒定时间校验），空闲不占用租户后端槽位；非主租户全部 DataHub 请求严格绑定本人 `user_id` 桥接，严禁跨用户或回退宿主服务器取数。

> **2026-12-11 Harness MCP 安全边界**：`/mcp/harness` 仅存 PAT SHA-256 哈希，改密/停用/重置自动吊销，工具面严格收口为 DataHub + Skills，禁止跨账号回退主实例并强制单 Token 每分钟 60 次限流。

> **2026-12-11 邮箱登录限流与子路径安全边界**：同一账号的用户名与绑定邮箱共享登录失败限流计数（重置/改密同步清理双桶）；`X-Forwarded-Prefix` 严格限制为小写 ASCII 安全路径段并拒绝非法前缀，Cookie 作用域收窄至 `<prefix>/`，HTML 前缀通过 `<meta>` 传递以满足 `script-src 'self'` CSP。

> **2026-12-10 安全与校验说明**：研究洞察正文与分节统一经 `SafeMarkdown` 安全渲染，无 `dangerouslySetInnerHTML`；`app.mjs` 浏览器恢复页按钮通过 `addEventListener` 绑定以严格满足 `script-src 'self'` CSP。

> **2026-12-09 多用户主管理员自定义模型服务商边界**：在多用户常驻模式下，[runtime.py](../../../app/research_web/multiuser/runtime.py) 仅为通过 `primary_storage` 租约核验的主管理员进程注入受管环境变量 `RWB_TENANT_PRIMARY=1`（非主管理员启动前显式清除）；[tenant_policy.py](../../../app/research_web/tenant_policy.py) 与 [model_profiles.py](../../../app/research_web/model_profiles.py) 通过 `custom_model_providers_restricted()` 对普通多用户租户继续强制执行 `official-only` 与 HTTP 403 `server_capability_disabled` 拦截，前端 [session.mjs](../../../app/research_web/ui/server/session.mjs) / [profile.css](../../../app/research_web/ui/server/profile.css) 同步保持非主管理员的禁用与隐藏保护，不削弱租户隔离与网关鉴权边界。

> **2026-12-08 OpenAPI 参数说明与 DataHub 运行时清单核对**：`api_parameter_docs.py` 仅补充只读元数据描述，不改变请求校验或鉴权行为；`runtime/datahub-tools-schema.json` 同步 `get_stock_kline.adjustment` 封闭枚举（`none` / `qfq` / `hfq`），不引入额外工具权限、网络出口或凭据边界变化。

> **2026-12-07 账号自助安全管理边界**：多用户网关新增已登录成员自助改密（`POST /api/server/me/password`，校验当前密码并强制至少 8 字符，更新 scrypt 派生哈希并撤销其他会话）与撤销其他设备会话（`POST /api/server/me/sessions/revoke-others`）；两项接口均沿用同源 Origin 校验、严格 Pydantic 字段校验（拒绝多余字段、不回显密码）及会话 Cookie 身份绑定，不放宽租户隔离或管理员权限边界。

股市分析 Skill 的内置证据规范与博弈模型卡按版本固化。外部行情和公告仍按会话授权及来源口径验证。

`rwb resident deploy` 与 `WebServiceManager` 强化了本地交付安全边界：源码目录须通过干净工作树与已验收身份核验，发布槽位目录以 `0o700` 权限克隆并将 `.rwb-release.json` 写入槽位局部 `.git/info/exclude`，所有 `Phase 2` 切换强制持有 `supervisor.lock` 与 `admission.lock`、校验 `<home>/resident/deploy-journal.json` 状态并在失败时自动回滚至 `<home>/previous`；同时保留未授权操作上下文下的 `test_resident_fingpt_cannot_restart_outside_its_operator_context` 拒绝约束及空 `weknora_origin`/`weknora_oauth_origin` 拒绝入库规则。

隔离文档返回首页时浏览器标记 cross-site，Strict 会话 Cookie 可能不随首跳发送。仅无 Origin 的
GET / 用户点击顶层 document/navigation 可取得不含账号数据、不签发 Cookie 的同源重入页，
固定执行 location.replace("/")；下一次首页请求仍走原会话鉴权，未登录则进入 /auth。
iframe、脚本 fetch、API、写请求与显式 null/外站 Origin 均不因此放行。

G2B 晋级绑定已验收制品、目标和前版，经原 Manager 身份与资源检查执行；维护只拒绝新工作，不强停已接纳研究。原凭据五卷不重建，Hot 状态尚无停写/回滚证明时不能据进程停止推断可晋级。

## 入站 MCP 的公开取数权限（2026-11-23）

`rwb.read` 仍只读本人明确批准的 public/synthetic 冻结资料，不调用 Provider。仅显式登记 WeKnora 时可另申请 `rwb.data.configured`（主发现范围收敛为 `["rwb.read", "rwb.data.configured"]`；旧 `rwb.data.query` 仅保留作为历史授予兼容别名用于 `rwb_datahub_status` / `rwb_datahub_cancel`，**绝不允许历史 `rwb.data.query` 令牌在不重新同意的情况下静默升权到 `rwb.data.configured`**）；同意页说明 DataHub 取数、账户凭据复用与生成快照，旧 grant 不因源码升级或刷新增权。控制与执行工具从实际 bearer 派生账号/grant，状态与取消核对 grant 上下文；返回前复验撤权，DataKey、凭据、路径和任意URL不交外部宿主。上下文与查询允许经过 service-only 的准确HTTP入口，原生会话、模型配置及来源配置写仍拒绝。[合同](../../research-web-mcp-datahub.md)

Cookie 不按端口隔离，同 hostname 的 RWB/WK HTTPS 回调保持拒绝；本机隔离样本使用 WK 回环回调，不证明跨设备登录。RWB `admin` 与 WeKnora 账号是独立身份，测试的隔离RWB账号不等于正式账号资料已迁移。实源只核过 FRED 七行样本，当前vintage/PIT、BLS与中国专业源及生产接管另验；两次独立Agent对话也不能当作原生子Agent或持久代码项目验收。离线协议、真实Host、真实Provider、模型与文件质量分别留证。

附接 MCP 五模式仅在 forward apply 与非完成后回滚的 preparing 恢复中，于真实持有的
BirthFence SQLite EX、安装作用域和原 Operations 内复查配置及前版健康／MCP／账号保全。
两项都成功才 execute 或删除准备 journal；任一失败保留原记录并拒绝 stop／checkpoint／切源。
回归应核对实际围栏顺序及失败传播，不能以替身调用计数冒充真实锁或部署证明。
Trial、Local Knowledge 完成后回滚及其他模式／阶段不泛化，原授权和身份门不变。
详见[范围与顺序](../../research-web-gateway-upgrade.md#附接-mcp-保全的围栏内复核)。

管理员队列只接受固定构建参数，保留私有文件归属/no-follow、干净源码与提交归档检查。
等待不持锁，真正构建在原锁内复核 stage 归属/预留和硬容量，不降低5GiB builder、2GiB余量及20GiB缓存上限；
不停止其他容器、退休他人账本或清未知锁。Docker设置、真实构建/健康与平台回执分别认证。

仅 `LOCAL_KNOWLEDGE_MODE` 接受同一私网主机的固定443和9443；9443必须为 HTTPS 根路由到
`http://127.0.0.1:18181`。可选8443须同时具备完整 HTTPS 配置及唯一根路由到
`http://127.0.0.1:8097`。未知主机、端口、附加路径、目标、TCP配置或Funnel均拒绝，其他模式保持原443检查。
预检、围栏准备和切换检查点均重验；回归与实际部署证据分别记录，不通过修改现场路由绕开拒绝。

Stage 中断注册显式选择 `--resume-registration` 和网段，核对标签、卷引用、目录为空及网络 IPAM 后复用原初始化步骤。

Stage 预留交接默认预览，显式应用绑定身份、原件哈希与计划摘要，并在原锁内复核停止状态和卷引用。

FinGPT 完成切换后的回滚核对受理版本、回执原字节、前版工件及账户保全信息。原件失配、活动研究或即将过期的会话会阻止回滚继续。

工作树退役要求真实 Web 监听 PID 和已验收 revision 一致，并核对回滚轮子的来源绑定与 SHA-256。Git 登记、路径身份、占用及可重建内容均须通过，共享准入锁保持到操作结束。云盘、未归并或仍含独有数据的路径留待核对。

问答工具逐页执行来源授权检查，并核验实际读取的网页原件字节，再返回带原件摘要的正文。

策略验证的固定升级检查完整产品树、原只读 MCP 设置和两端运行身份。原锁、保全和失败回滚继续覆盖主实例与附接网关。

开发镜像标签只作用于构建输出。登记前核对完整镜像 ID，查询失败时保留上一条 `dev.image` 记录。标签回归使用离线 Docker 命令替身，无需启动容器。

Radar 时效升级沿原三锁及 BirthFence，主实例与双入口核对配置和运行身份，保存实际 MCP 状态并复核回滚。

Radar 明确过期、缓存标志异常或有效期无法核验时，Research Bot 在模型提交前停止。真正缺少缓存标志时，可使用源报告的北京时间批次生成时点，并按十分钟有效期及非未来时间验收。

Research Bot 固定升级沿受管源码与合并证据、空闲准入、原三锁、BirthFence 和可恢复事务。角色切换前后核对现有 MCP 状态及保全结果，真实模型和定时执行独立验收。

物理目录不匹配、Git 元数据位于云盘或存在未完成维护事务时，常驻恢复明确失败。原凭据、令牌和私网认证仍由既有边界保护。

财经日历沿同源认证和账号 Host 隔离。浏览器只能传固定筛选枚举和有界日期，不能指定上游 URL；快照引用不得跨账号复用。

一次性首批操作不接受任意来源URL或浏览器可信声明；预检不入库，执行按账号和幂等键留证；现有资格和关闭门不变。

市场V2保留普通Git hook和前后身份验证；切换失败记录角色与耗时并回滚。旧隔离保持，新SHA仍须完整CI和实页验收。

网关转发已提供的明确操作标识，修复登录页面手动事件请求被Host403拒绝的问题；该标识
不能代替身份、同源、页面用户或后端tenant key校验。cookie、Authorization、代理头和浏览器
自选tenant key仍不透传；缺失/非法意图仍拒绝，GET与只读MCP不因该头获得写权限。

三地综合总览沿账号隔离、同源、明确用户动作与幂等刷新；浏览器不传任意来源 URL、
价格数组或可信准入声明。迟到响应受路由与账号身份保护，事件事实、研究分及正式启用
分别核验；采集日程和入站 MCP 不因首页浏览或部署自动开启。

## 策略验证输入与活动控制

同源账号可用明确动作导入有界 ZIP，服务只读取预定义数据成员并重算哈希。上传的程序和报告没有执行或资格。运行计入 Host 活动见证，输出留在账号研究存储。详见[策略验证](../../research-web-strategy-validation.md)。

## WeKnora 身份、时点与冻结门（2026-11-06）

按命中 ID 反查时，所有选中标注的来源都须通过当前版本与授权检查。即使结果为空，仍复核同步开关和会话。回归覆盖无授权、无匹配、时点过滤及转述位置。

团队证据只接受服务端按当前成员授权发布的引用。核对主体、团队、项目及 WeKnora 绑定后，用当前账号逐项核验。整批初读后重查候选的分块、原件和文档状态，返回前再查资料库、绑定和索引。任一来源失权或版本失配即省略整项。测试应覆盖读取后一项期间前一项撤权，以及索引不可用时拒绝返回空清单。列入清单或冻结成功均不授予历史计算资格。逐项复查无法保证不同文档的权限同时生效。System 在确认接手时仍须按当前主体重新检查权限和版本，不能将清单当作授权凭证。

本地解析须独立显式操作，逐页核对授权和当前版本。撤权、替换文件、错误来源或版本均不得返回原文。

L0 盘点与登记要求明确用户动作，读取前后均复核账号绑定、自有库权限及固定目录归属。拒绝绝对路径、目录穿越和链接，复核期间文件发生变化时单项失败。离线状态隐藏仅登记条目，登记不授予历史引用或加工权限。撤销时重新核对当前来源、库权限和目录归属，只移除本批新增、版本及摘要仍匹配且未被同步接管的关联。重复撤销不再移除关联，原件保留。

正式单轮授权要求认证用户在首条 Prompt 显式选择既有 scope，Host 将 scope／请求摘要原子绑定原回执。工具调用同时核对 DataKey、可信原生 caller 等于获准根会话、当前 grant、运行中的原生根、首 turn 和原消息 requestId；网络读取后至回执发布／正文返回前复核撤权、取消及原件身份。子会话不继承根 grant，正式失败不回退普通 current，旧普通 current 调用保持。单轮授权不会授予冻结、历史 PIT 或正式定稿权限；源码／离线反例与真实宿主验收分别记录。[合同](../../research-web-weknora.md#host-批准范围的单轮研究)

薄适配仅向操作员指定 origin 发送原生用户 JWT，逐请求校验当前身份／空间及共享权限，不降级管理员或空间 Key。绑定 owner 来自当前 Store 根，跨账号复制的元数据和证据拒绝；密钥仅走受保护后端，验证错误不回显 token／响应体。原件与分块均固定指纹，报告 scope 的明确时间批准不能由模型或内部工具创建，晚于截止和未知日期在检索前拒绝。证据写权限与读取权限分开，旧四工具只读 MCP 不扩权。

普通证据 GET 及冻结回执不返回标注。转述查询仅接受用户动作，拒绝内部 DataKey 回调、异会话、读取途中撤权与来源版本漂移。对象名称和转述路径为用户待核输入，原件数量不证明观点独立。离线证券候选禁用内部读取，匹配前后复查授权快照与摘要，失效时隐藏候选和计数。

双用户、撤权、过期、白名单逃逸、原件及分块漂移、篡改和保全失败分别回归；合成门不证明真实 WeKnora／宿主／报告已通过。同步目录标记绑定账号根、origin、JWT用户／workspace及自有库，拒绝其他账号占用、链接和任意root；资料扫描、网络与发布沿既有 admission，停机维护不绕过。当前知识工具仅接收可信会话和命中句柄，读取／冻结前后复核权限，未知来源时点保持 `historical_eligible=false`。原实例启用服务端只检索profile，本机Ollama的内网代理只允许embed/show及只读诊断，拒绝pull/chat/generate；云端模型只获必要片段。冷备恢复、真实模型与零生成、浏览器、最终候选CI和业务报告独立留证，旧付费台账缺口保留。[合同](../../research-web-weknora.md)

统一导航profile固定5ff→b192及独立常量，完整union/blob/mode冻结；额外tests/README/workflow拒绝。NAV旧cfg必须严格False，升级和回滚实际local/private health均要求MCP=False；Native未知假值不是空闲。controller/evidence/自动名单不变，三锁、全账号保全、BirthFence、永久source及失败恢复门保持。

## 事件部署的封闭授权与拒绝条件（2026-11-05）

用户授权 Mac mini 部署事件时间线、日历效应与六维研究评分，采集日程保持 off；`apply-events` 不继承 TRIAL 的历史丢弃权限，不删账号、事件或研究历史，不更改 controller、自动升级白名单、依赖或固定 DSH，不开启实际模型调用。

维护仍须原三锁、BirthFence、全账号业务索引与 `@events` 保全；Native 真实空列表、全账号事件源严格 disabled 证明在各 phase 及恢复时重验。未知状态、SQLite WAL／SHM／journal 或孤儿标记均拒绝，不靠修写现场使准入通过。最终候选三项 CI、同候选 Mac bootstrap、真实备份／切换／认证页面各自留证；离线反例验证和旧版空闲不替代这些验收，见[部署合同](../../research-web-gateway-upgrade.md)。

三分类不授予工具权限，原方法组合、版本、来源准入和会话审批继续强制。方法复制先验证源规范，拒绝工具／文件／依赖扩权；副本不产生旧方法采用证据。

事件研究新增个人原件、版本、PIT及holdout边界。当前输入与历史验证摘要分离，来源权限和
时点逐次核验；客户端不能给原件、预测、交易规则或评分赋权。资料恢复不得移除已打开历史，
无法证明完整历史时保留资格对账栅栏。后台导入、验证与适配器在实际worker排空前维持活动
见证；采集使用原Automation调度器，默认关闭，不扩大租户已关闭的通用调度权限。
真实数据、工程合成测试、Mac安装、跨平台、常驻部署与生产启用分别验收，详见
[事件研究](../../research-web-event-research.md)。

## 入站 MCP 的独立授权边界

公开 server CLI 的最小环境交接只传递规范字符串 `RWB_MCP_READONLY_ENABLED=0|1`；缺省、空白变体及其他值关闭。此例外限定在 server dispatcher，不扩充共享 Docker／Native 环境白名单，不传递其他 RWB 开关、模型或厂商秘密；日志不包含无效值。真实 Doctor 子进程验证账号库和私有文件不变，serve 测试只核对交接参数，不启动服务。

现有账户登录后还需显式应用同意；授权码 60 秒/单次、access 600 秒、refresh 7 天并轮换，持久化仅摘要。PKCE S256、固定 issuer/resource/scope/回调和每对象审批共同约束读取；刷新重放撤销令牌族。账户禁用或改密同事务撤销，普通浏览器退出保持独立授权。客户端声明材料公开不能扩大权限，旧 invalid 报告不能借新入口导出。

真实 HTTP 必须验证无令牌、Cookie 冒充、错误绑定、重放、恶意回调、读取中撤权、四用户隔离、十个独立授权实例和容量忙碌；Provider/模型/研究会话计数须为零。仅原生网页登录同意及批准材料报告的独立复核能证明 Codex 实链。其他宿主、私网双设备和常驻部署单列，未执行保持 NOT_RUN。见[合同](../../research-web-mcp-facade.md)。

## 测试夹具和日志证据的清理边界（2026-10-31）

新本机测试临时根须在生成前绑定任务、候选、批次/用例、UID、设备和inode；工具亲自运行pytest并固定真实退出码、根外JUnit与stdout/stderr完整哈希，核对打开文件与根内所有硬链接归属，再用同父目录隔离及安全删除。隔离后和重入临删前复查路径类型、inode、大小和内容hash；失败、未知、外部硬链接、被替换的路径和新出现的文件均保留。新交付任务的日志归档先对现存文件做精确保留/丢弃并集，丢弃只接受同任务已退休批次回执明确列出的stdout/stderr，且退出码、用例、JUnit与原始输出互相吻合；保留集上限128MiB，旧ledger不被静默重新分类。该控制面不读取业务正文、不授予研究/模型/部署权限，见[留存规则](../../research-web-storage-retention.md)。

## v5 handoff 的授权与未知保护（2026-10-31）

新模式只接受固定 90e predecessor 的原字节、inode、源码、旧 pyz／job、冻结 consent 与新资格绑定，先持久化意图再交接；小型恢复 pyz 不授予任意源码／PID／账号接管权限。fresh retry 仅以已退役的 immutable rollback 回执、无新工作和固定 db2 quarantine 原件授权新事务，不清除隔离标记或放宽普通重启。

真实三 EX 锁、安装 lease、BirthFence DB EX 与已知 PID birth／argv／UID／image／PGID／port 证据仍必需。每事务最多 8 项 spawn 意图，pending 不得按 missing probe 自动再启动；未知 job 停止／owner／mkdir 结果留栅栏，终态只释放本事务 namespace。原 15 账号及模型／业务范围不变，admin＋新 test 的账号缩减须在终态后单独授权执行，不能改当前 consent。合成测试、原 CI import 与源码资格不替代真实 quiescence、认证页面或 Docker／Windows／Linux 物理证据，见[安全交接合同](../../research-web-trial-successor-handoff.md)。

## 用户授权丢弃的窄例外（2026-10-30）

用户明确授权历史 RWB 试验及 Wind UNKNOWN 丢弃，仅封闭维护模式不再以旧未知状态独立否决部署；这不将 `active: null` 认证为空闲，也不取消普通模式的未知拒绝。账号、模型设置和非试验配置受保护；只对重新验证身份的已知 RWB 进程执行授权停止，不终止外部 Wind Terminal。

三锁、BirthFence、停写后保全、归属／inode 复核及完整终态回执构成原维护边界。错误 owner、无法确认停止、spawn 身份未落盘或未知目录创建结果保持栅栏且不自动重试。三份离线模块与既有 CI import 检查不调用模型，不能替代 exact-SHA CI、真实备份、常驻切换和登录后验收；详见[试验退役合同](../../research-web-trial-discard.md)。

专业协作原生控制只接受既有DataHub私有密钥认证的固定/internal/data/specialist-control；浏览器不得提交执行完成或用量。模型仅提出DAG，程序校验角色、依赖与预算；尝试、子会话及请求turn/step在原生提交前留痕。账本位于账号根的私有specialists目录，脱离模型可写workspace；角色不授予额外工具权限，原租户与守卫边界保持。

独立报告入口沿原 canUseReportWorkflows 主管理员展示约束，未认证/普通租户手填新路由无操作与数据投影，后端权限保持独立。旧受理未知只走原显式核对接口，不自动重发；质量 invalid 或定稿 invalidated 时交付及证据链接均关闭。

完成回执不能跨取消窗口取得新saved：每个JS await后与dispatch前检查调用signal，Host在原锁内核
服务器accepted receipt及同key/task/marker的accepted true，并精确绑定本execution任务。客户端status、
单sid flag、时间先后推断不授予取消或完成权；未知身份保unknown，已saved历史不回退。Mac真实Native
六矩阵覆盖接受/拒绝/先保存顺序、真实锁排队及早于start的取消，纯字段反例与原取消门独立验证。

研究场景首批（2026-10-27）保留原账号、DataHub、能力原生发现和报告质量边界；不接受客户端owner／资格表／任意源路径授权。身份不符、已知数据越过截止、原件变更、撤权或未知来源链硬拒；种类或PIT缺口仅能形成明确不完整草稿，不能绕禁用或比较证据门。来源链在多跳／旧式交接和读取／导出／发送重验，祖先保全沿原锁；新质量schema2只加强场景绑定，旧schema1字节和历史回执兼容。摘要文字及关系声明没有因引用一份报告就自动获得该报告的质量等级。

邻近反例覆盖多跳撤权、软删及拒永久清理、未来日期、正式assets参数误配、缺第二原生能力、搜索Enter零创建、证券切换窗口、旧基金交接及结构化资料原件定位。Mac临时Host／Native替身和桌面Chrome视口用于本机合同验证；真实模型、供应商、常驻登录页和实体移动设备分别验收，不能由fixture通过推导。当前源码／测试及结果见[本轮报告](../../../.ai/reports/2026-10-26-seek-alpha-core-parity.md)。

MARKET_BREADTH沿reader193f4fcc、web.lock7c631d4f及原完整产品并集/模式/哈希检查；前版b800、产品4c72固定。活动或未知拒绝且零停机/安装，不授权Wind恢复、清污染标记或周报维护桥。全部旧profile、controller及evidence信任边界保持。

来源初始化回归使用真实 ResearchService 构造和真实 resident HTTP 投影，Native 与凭据外部边界在无网络/内存夹具内隔离。实际请求登记、取消和 tombstone 仍走原 reader，缺失/异常见证负例保留；补丁不认证旧 b800 空闲或允许停机。

Wind 清理恢复准备验证缺字段、混合未知、晚到忙状态、只读快照零创建，以及安装租约和单 PID 信号边界。私有停止构件无强杀后备但不是完整维护事务；未持三锁/BirthFence、缺旧 Host 见证或不可变控制器不兼容时均不能执行恢复。源码/CI与现场停启及数据保全分别验收。

v2首处复用真实LegacyBinding与原非活动前提，Host.active严格bool且不伪装false，Native必须明确空list；桥后真实完整g再验与fresh strict禁止None/假值混过，原idle/全账号/市场门保持。旧通用verify_primary不修改，恢复stopped不强加live要求。

可信周报scope必须同时通过trusted_weekly_context与weekly_verified_evidence并重查owner/启用/模型/用途，不能以模型材料证明数据。13工具范围在Native可见列表及每次调用veto中执行，行情刷新、数据库、Automation和MCP不授予。冻结文件拒绝链接/非regular/nlink异常/越界/超32MiB，weekly不隐式授读整个inputs；ordinary scope保持。RPC claim失败不调用，未知/重启/双击不重放。

`reviewed-market-preview-v1` 固定前版36fd990c、产品e56d9718、严格reader193f4fcc与既有锁文件。原全账号后台/工作流、市场inflight、维护锁、BirthFence、业务保全与失败恢复门均保留；测试和候选浏览器覆盖不冒充部署，旧模式及凭据权限不修改。

资产V9只修复已复现的CI证据容量阻断：压缩下载仍限8MB，ZIP总展开仍限64MB/2000项，单job展开明确限16MB，保留完整流、UTF-8、CRC、唯一路径、checkout/tree与时限校验；超过新上限仍拒绝。固定产品b500fcbe、实际前版b4384470和新reader哈希，V1–V8旧身份保持；无新服务、HTTP、依赖、秘密、数据根或执行引擎，原图拓扑保持。完整候选须重新Router/独评/原三CI/Mac安装；实际空闲、全账号保全和认证页面另证。

资产V8不扩大自动兼容白名单，不改变不可变controller/evidence或凭据权限；校验固定产品祖先与完整union blob/mode。后台跟踪、自动化、Workflow、市场及资产查询活动/未知均拒绝；恢复与全账号档案保全不可由CI或画面成功替代。

历史验收必须同时验证可信Run用途/冻结上下文、原件独立重放、全部数字引用及文件哈希；snapshot自报历史/正式都不能改变模式。Host渲染先加标签、bind及产物重验后取最终SHA，删除标签或篡改用途即拒绝。finalization与正式pointer/manual gate再次拒历史，即便quality passed也不授予定时资格，原正式采集门保持。

华安 v2 维持 latest、完整路径并集/blob/文件模式、固定完整CI读取器、BirthFence、全部账号与dossier保全；不得为已前进主线忽略检查。前版5343e18d和组合产品56709a8d固定，旧目标2e1ba701授权不自动扩展为新增产品授权。

华安封闭模式只增加原升级器的固定产品分派，保留完整路径并集/blob/文件模式检查、reader5c3077、旧profile隔离、BirthFence及全部账号保全恢复。前版或产品不能经运行时覆盖；当前5343e18d身份和真实空闲须执行锁内复查。1745项离线及代码评审不认证实际部署，明确授权与同候选原三CI仍为独立门。

## 今日发现安全与验收（2026-10-23）

固定公开Intel GET不传本地凭据/任意URL；第三方判断与归档不提升为Host已抓取全文。GET selection只接受owned feed_id/horizon/theme及已登记event_ids，返回独立scope feed；不开放任意URL、跨主题或客户端正文，也不污染首页。事件revision/完整详情Hash、当前用户会话/cwd、dataset原件/manifest/context逐项重验，内容不是工具指令或授权；未知创建/受理不重发模型。服务器泛用Automation保持0，仅宿主RWB_DISCOVERY_TRACKING_ENABLED=1允许固定来源/只读工具/无外发的已同意计划，RuntimePool恢复仍经身份与容量门。16项初版手动合同及原110项闭包日志为阶段证据，最终Router/独评/同候选CI另记；真实模型质量、生产计划、常驻与其他平台保持NOT_RUN，见[合同](../../research-web-discovery.md)。


2026-10-23：terminal profile只允许源码冻结的前版和产品检查点祖先，不开放浏览器／CLI任意SHA或自动兼容白名单；原controller／严格evidence读取器、账号／秘密namespace和恢复权限保持。最终工具／产品组合仍需独评、完整Router及原三CI，CI每成功job的真实checkout／合并tree／完整日志须绑定；实际认证页面及全账号保全单独核验。当前本地检查不读取秘密、不切换服务，详见[部署合同](../../research-web-gateway-upgrade.md#全市场终端固定部署2026-10-23)。

新增市场分析GET与组合预览／确认POST继续由现有身份、租户及维护门保护。确认令牌只属于当前账号已规范化预览，输入变化／离页／隐藏／账号变化使前端票据失效；服务端验证大小、证券、数量、现金、币种、上海日期及风险字段，不接收券商凭据。估值逐行核验aware行情与快照时点、真实缓存状态；过期／未来／无效／停牌参考价保留来源但不合计成当前总值。
构建器对账明确拒绝环境重定向、错context／socket／引擎、同名未知资源及部分缺失状态；apply在共享锁内重验preview。所有恢复前置条件必须在首次stop之前成立。已观察的活动build/bake（含全局选项）使操作拒绝；Docker命令绑定desktop-linux并受超时限制。

2026-10-23：市场历史仅在当前用户原缓存中保存；昨日要求完整收盘/交易日历/逐股真实金额，资金限同源同scope同key，不读取其他租户或放开Wind/Office。原维护准入、字节/行数/并发上限与失败保留完整快照保持。 具体来源、缺口与缓存合同见[DataHub](../../research-web-datahub.md#无会话全市场数据)。
华安 Excel 继续复验主管理员资格、Host 资源归属和配置摘要，原生观察须绑定不可变导出哈希。未知工作簿创建保留 sticky 状态，close 不能伪报清理完成，Provider 共享槽继续拒绝新请求。模型无权自填证明或绕过独立时间/日历/定稿门。

## 筹码输入边界（2026-10-23）

新输入复用已有账号DataHub/连接namespace、Broker准入、单并发/15秒预算和真实Future排空。只开放单A股固定换手因子和32日期封闭合同；字段定义、响应身份、日期覆盖和单位先校验再发布，拒绝任意表达式、跨账号快照和未核实量额换算。冻结raw与研究引用不改写；偏好严格范围/类型/枚举校验，无新增秘密入口、数据库或权限。独立评审、源码/合同回归、真实供应商预检和浏览器可见结果分开留证。


固定公开indices桥只接受Host内构造的12指数合同，浏览器不能提交actor/scope。当前Host用户根、仓库根、profile id/owner/enabled/config摘要和来源配置/合同摘要在读写前后复核；数据库不可用才允许明确未持久化，授权/合同失败不降级。公开访客源没有独立grant，不能声称该不存在的开关可撤销；真实profile撤销与跨用户根拒绝有离线回归。共享/私有Wind/周报与tenant策略均不扩权。

资产v5大索引修复仅让该profile复用既有64 MiB read_business_index：路径／普通文件／NOFOLLOW／大小及JSON对象校验保持，错误仍日志并失败关闭；元数据保持1 MB，旧profile绑定、固定PREVIOUS／PAYLOAD、controller／evidence字节及保全／恢复门不变。没有新信任边界、权限或外部输入；不通过裁剪8.67 MB业务索引或放宽读取检查消除故障。PR187文档／结构门失败保留，补齐后仍须原完整约束、独评和同候选三CI。

资产交互v5固定PREVIOUS=51f09、PAYLOAD=PR185真实merge9bc4；原review_assets继续核对产品祖先、完整路径并集、blob、模式、干净checkout及源码／发布仓库身份，运行时不接受任意旧版或产品SHA。旧profile、不可变controller／evidence、自动兼容白名单、账号与秘密namespace不变；原维护锁、BirthFence、明确空闲、全账号保全和正式recover仍为硬门。没有新信任边界或认证流程，01／12安全相关图保持，产品三CI不替代v5最终独评／CI／真实切换证据。

行情缺口部署使用封闭 `reviewed-market-gaps-v1` / `apply-market-gaps`：旧版固定 `99d3ee34977c47189a5638207c109a555f52a687`，产品源码检查点固定 `9faeeca3003a912ca75799fb27b635ba1bb87a1a`。检查点为本轮产品修复的不可变祖先，最终操作员/产品组合目标仍必须最新已合并 master、独立评审和原三项 exact-tree CI（含 Mac 干净安装）合格；不把检查点冒充合并版本。复用原 version4 保全/恢复，并在原维护锁内额外核对 MarketService 的 inflight 明确为空；未知或正在采集时不切换。旧 profile、controller/evidence/网关模块字节及模型/账号权限保持，无新部署节点、HTTP或依赖，原图准确。

全市场缺口修复（2026-10-22）：股票列表增加东财官网 f292 交易状态；同身份、同日单股接口有界补取空成交额与停牌参考价。停牌、未上市单列，不计平盘；已上市股票成交额全部覆盖后才合计。沪深大盘日线资金改用已实测访客端点，使用自己的来源、日期、采集时间与返回行数，不沿用板块元数据。无新依赖、来源权限或研究会话；原 Host/MarketService/DataHub/东财拓扑不变，现有图及 API Atlas 不重画。

2026-10-22 全市场常驻部署使用封闭 `reviewed-market-overview-v1` / `apply-market`：旧版固定 `4d2e3c408663b64be9e58b03213f4ca8f1152733`，产品固定已合并 PR179 `5de7e5f2db95b8b501905af9cfdc30e8fe84db0b`。复用原 version4 事务、空闲准入、BirthFence、全部账号索引冻结和内容寻址恢复；旧 profile、控制器、证据读取器及自动兼容白名单保持。操作员候选须独立评审及原三项 CI／同候选 Mac 安装通过，再按用户授权切换并在真实认证页面验收。 该封闭部署事务本身不新增服务、HTTP、持久格式或依赖；它沿用当时已审的图与 API Atlas，不要求重画 HTML/PNG。Windows/Linux 原生与 Docker 产品层保持各自未执行状态。

2026-10-22 资产目录搜索沿认证账号Store与连接namespace隔离。DataHub显式resolve `search_assets/tinysoft`，读秘密前后及Provider返回后复核当前授权／配置指纹；目录缓存只在同指纹下返回，旧授权不可借stale复用。搜索q≤80、返回≤50、完整目录≤20000条／8MiB，冷启动只合并一个后台loader并节流失败重试；不接受会话ID、凭据、路径、表达式或任意供应商端点，不启动研究／模型。缓存使用NOFOLLOW／目录fd／普通文件检查，固定pending以本次创建fd身份认证，未知pending保留并失败关闭；真实Future和跨批次loader共同进入resident空闲／关闭边界。

按需区块load复用原观察和会话归属；封闭AssetBlock、来源和完整合法日期对，成功缓存／合并也先持久幂等签名，同键换条件或加载中来源／范围冲突409。显式来源变更须实际保存并查询，不静默返回旧源。初始／旧refresh／load共用锁，持久化失败不启动查询，原位回滚仅本次字段，保留其他活动block及共享引用；旧快照可读但不能冒充本次更新成功。规范历史只能history-job发布，原复权因子白名单不扩展。

天软结构化资产Provider只允许已审固定表／字段和预定义因子，读取前校验metadata，不开放任意repo／公式；财务按真实报告期／公布日，不以行情窗口截断或混报告版本。单位／币种缺口、未提供行业PE／PB、资金流出和构成均不补造。股票公告events只有标题／类型／日期，不授权模型分析。新闻／公告继续独立Golddata只读接口，60秒账号／证券／栏目缓存不转换为DataHub研究证据或Hot采集。宏观／ETF／指数能力、Windows／Linux验证和跨平台支持不从此次A股预检推导；来源、浏览器、安装CI和部署各自验收。

库命中、收据重放及每段补数均重新验证当前来源配置与授权；撤权后不能继续发下一段SDK请求。公开SDK仅固定模块/最小环境/私有临时HOME自有子进程，不传厂商秘密；这不是插件OS沙箱。共享/个人商业许可不得根据同名指标推定可共享，生产权限与迁移不由测试授权。


2026-10-22 插件安全检查：固定 ZIP 摘要与精确权限审核、不可变版本/旧会话 pin、撤权即时复验、MCP 原生安装确认/OAuth/会话 grant、当前 artifact/config/schema 再校验；受管本地 MCP 只开放 macOS 固定 Python 的离线 Seatbelt：安装树/runtime只读、独立scratch可写，禁网络/子进程/Mach/IPC及凭据环境；新offline-sandbox权限和政策/runtime/安装树/schema摘要逐次复验。Node/npm、宿主site-packages与非macOS本地执行失败关闭，固定远程端点保留原合同。真实SDK canary与Host/DSH/浏览器验收分开，详见插件合同。网关凭真实 AccountStore cookie 角色，以固定路由与一次性 HMAC 绑定 owner/backend/body，不信任浏览器 role header。空闲重启双阶段冻结出生并只处理 Pool 自有 PID，未知保留 fence；Hook 使用独立 macOS Seatbelt、空 HOME、最小环境、默认禁网络/Keychain/宿主秘密及显式文件 scope。共享审核不复制个人秘密，卸载只删除自有副本；具体支持与限制见[插件合同](../../research-web-plugins.md)。

2026-10-22 v4精确固定旧5495与PR180真实merge产品`9b436613aad9136f4959c992c89dd72fc7354ed5`，候选654fa6/preview2e069只作历史tree证据。完整路径并集/blob/模式/祖先、干净源码及角色仓库身份、原锁/真实空闲/全账号索引保全、controller/evidence字节和旧v1/v2/v3恢复全部保持；不开放任意SHA或新依赖/workflow/产品差异。旧v3恢复和产品三CI不代表v4最终资格或已部署，无新权限/协议/拓扑，不改生成图。

2026-10-22 Wind部署v3只接受精确previous5495/PAYLOADa0ff3ae2，完整路径并集/blob/模式/祖先与干净源码身份仍强制；未知产品、依赖、workflow、图表HTML/PNG差异拒绝。controller/evidence字节、自动白名单及旧v1/v2恢复不变，不开放任意SHA部署。本轮已获常驻部署授权，执行仍限定root在候选CI/评审后持原锁证明任务/真实Future全部空闲并冻结全账号索引；不接收或迁移秘密，不修改认证和数据隔离。原安全/部署拓扑无需重画。

2026-10-22 历史任务及指标偏好沿现有认证账号Store；task/observation/session归属、配置摘要、manifest/raw/factor hash和代次/旧指针比较共同限制缓存与规范发布。`factor_macro`仅允许三种封闭series、单规范沪深股票、≤500个非未来唯一日期，不开放任意repo/公式/宏观全集。缺因子/上市日/锚点、重叠冲突或版本变化失败关闭，旧快照可读；公开job只给安全失败码、进度、覆盖与核对键，不输出私有路径/raw/factors。purge前排空真实Future并核验缓存归属，未知状态保留并阻止切换。真实预检的原始市场与因子只留私有logs，不入Git；两股票预检不认证全市场。浏览器、来源、安装和DSH质量门分别验收，详见[DataHub](../../research-web-datahub.md#资产历史任务与固定复权)。

市场接口复用现有身份及租户数据根，固定来源、字段、板块代码和枚举，不接受上游 URL、公式、路径或凭据；刷新 POST 经过维护准入，GET 无取数副作用。取消只释放当前刷新请求的订阅，其他读者继续；CSV 对公式起始字符安全转义。新增市场入口不开放租户连接配置、Office、Wind 或 MCP；完整分页和安全响应分别验收。

资产观察 v2 是封闭的固定版本身份，旧主实例／网关只接受 `9bc12355`，产品只接受 PR175 的 `93d62be6`；祖先、完整路径并集、blob、模式及证据读取器摘要继续强制，回退／删除路径不漏检。最终工具的干净 checkout、真实模块、生产 venv 和各仓库身份均验证后才进入原持锁空闲事务；不修改忽略规则、自动白名单或不可变控制器。两资产 mode 保留全部业务索引摘要和恢复检查，未知状态拒绝切换。

AF指标迁移保留原认证、每用户数据根、封闭区块、快照及取消边界。section_sources只接受来源ID，section_ranges只接受history／activity／margin完整合法日期对，不接收路径、表达式或凭据；显式专业来源失败不扩大为自动来源。valuation复用现有market_snapshot权限，不新增Provider。固定本地ECharts／Chart.js不引入外部CDN；公式、180桶估算筹码及页面空态不获得研究事实或质量认证。真实CJPY、同候选Mac安装、浏览器交互和原DSH质量证据各自留验。

CI日志下载采用120秒上限，普通命令30秒、日志8MB上限、真实checkout树、三CI与独立评审仍强制。资产专项仅接受固定读取器完整SHA256和100644模式，变更/缺失/回退拒绝；不改自动白名单或不可变controller。

资产部署profile固定c688旧版和PR171产品；实际差异和固定产品改变路径都校验blob/模式，不能通过回退使路径从diff消失来绕过。新mode不修改自动白名单；资产观察/DataHub非终态也拒绝停机。真实Git负例、双profile恢复及原不可变控制器夹具分别验证边界。

受管Git主线恢复可从已发布PR的等待/失败状态进入，仍逐一核对真实主线前进、已获取Git对象、原PR head、旧候选/新主线祖先及干净的受管工作树；保存旧回执并保留修补计数。相同基线、未知身份或并发变化继续拒绝，不通过减少计数放行CI重试。

资产观察单区块刷新沿已有 Host 认证、用户数据根和会话快照边界，参数仍由封闭 `AssetBlock` 与原观察请求限定；不接收路径、厂商表达式、凭据或任意新查询。幂等键先校验再哈希落盘，加载期间的冲突返回 409；持久化失败不得启动上游请求，取消或重启不自动重试。公开投影排除内部刷新键、原请求及 sample，旧 dataset 与失败码并存时 UI 必须显示本次未成功。Wind 的指标/期间等价校验、显式股票类型及既有 60 天边界保持，不扩大专业来源准入。新闻/公告继续读取既有 Golddata 只读路径，旧地址兼容跳转不能触发 Hot 采集或模型。

不以开发仓库 common directory 覆盖发布角色身份：分别核对 canonical Git 目录、inode 及精确 GitHub origin；apply、安装和恢复均复用这些约束。换源、换目录或 inode 变化先拒绝，不弱化恢复包自身及合格源码身份检查。

固定五个导航文件在没有出现在 Git diff 时也逐一核验，拒绝通过回退为旧 blob 隐藏必需产品内容。

导航附加范围绑定 PR168 精确祖先、五文件 Git blob 与文件模式，其他产品仍逐字节绑定原模型基线；拒绝任意额外 UI、后端、依赖及模式替换。冻结恢复包携带同一检查，自动白名单、控制器身份、空闲与全量保全门均保持。

模型服务商联合升级限定旧基线与受审产品 blob，恢复核对自身源码/pyz、目录 inode、wheel、原不可变控制器与 LaunchAgent。全局冻结先落盘，确认私网根实际返回 503 才建主实例 journal；不改 Tailscale 路由。终态清理异常不在原栈重新停机，须重新取得全部保护后恢复。

部署前先验证恢复任务同一PATH下的既有Git LFS，工具不可用时不建恢复artifact、不进入栅栏或发送信号。受限launchd环境的真实Git钩子回归覆盖冻结包回滚；不绕过钩子、不修改全局环境，排空超时仍禁止强杀。

v3 static-gateway在primary/旧网关到目标均限制UI及确切受审升级器，后者blob须等于冻结工具；工具段保持原限制。独立恢复重新核对三段离线身份，v1/v2 helper不接管v3，全部原安全门保留。

静态产品携带网关升级器时，payload helper 必须与冻结 tool revision 的 Git blob 相同；删除、替换、未知后端、依赖和 controller 变化仍拒绝。stage-primary-ui 拒绝其他候选/恢复 journal，准备后仍须原不可变控制器执行空闲与回滚门；不使用临时 monkeypatch 放行部署或恢复。

账号管理迁入设置不改变后端鉴权：浏览器普通用户拒绝挂载管理面板，API仍独立校验管理员。密码只存在当前表单DOM和必要的提交请求，重绘复用DOM，离开页、取消及请求结束清空，不写应用状态/存储/日志。写操作不自动重试，停用/停止/改密保留确认；重置自己密码后回到登录。浏览器验收使用隔离假接口，不能操作真实账号或研究实例。

网关apply-ui为显式管理操作：旧网关→产品仅UI/docs/tests/report，产品→工具仅升级器及docs/tests/report；两段Git祖先、路径和blob及两份GitHub资格分别认证。version 2独立恢复包验证自身内容及实际primary，旧helper在副作用前拒绝该版本；不能以进程内临时放宽review替代恢复合同。原EX锁/出生栅栏/排空/保全不减，发信号后未完成必须保留recovery_required。

自由分析的数值绑定由系统入口和Host独立重建共同执行，不依赖提示词：拒绝Unicode/中文分数/英文数词、裸数字和手写算式；只接受同节所选观测或有界系统配方的完整事实/公式引用。新receipt policy阻止手写payload降级，旧报告不补写policy。Host重建声明、笔记、引用和presentation，并检查审计文件实际字节与语义core；自洽的伪造SHA不能认证文件内容：HTML逐字节重建、DOCX有界ZIP成员/内容逐一核对、PDF invariant确定性字节核对（含可见绘制，不能只查文字层）。解析错误归一为invalid，附件和内容错绑不作为资料缺口放行。原research_quality.py未修改；来源真实性、可比性和解释性分析仍可incomplete。

恢复预算仅扩展专属journal到16 MB，保留通用配置1 MB门；同一O_NOFOLLOW fd有界读取并复查inode、UID、mode、nlink、size与时间。大manifest超过预算时在首个信号前撤本事务栅栏。退出后遇到zombie/签名变化/重用都只等待，不再向该PID发信号；超时延后而非当作退休。

Mac的proc_pidpath把gateway PID实际映像与当前生产venv解释器映像精确绑定；argv0仅允许配置路径、其canonical路径或该映像路径，完整模块/root参数必须一致。发送SIGTERM前再次核验；未知PID、读取失败、foreign映像均拒绝。Mac Bootstrap执行同一原生探针，Ubuntu不冒充该证据。

网关更新必须同时证明不能出生新私有实例、已接纳HTTP已优雅排空及primary Native/Host/自动化空闲；单次owner=0或active=false不能代替。目标持久gate在认证前拦GET与控制操作；未知owner/auth/key/进程、SQLite sidecar及版本不匹配均拒绝。失败先落rolling_back再恢复代码和匹配绑定，不恢复业务旧快照。详见[安全升级](../../research-web-gateway-upgrade.md)。

日期合并出版 meta 与正文 header，冲突保持 unknown；只读缓存同样检查。GDP 只支持明确年度公报主段、核实完整肯定句和明确全年列/计价注释的表格；错列、否定、错期和互相冲突的值拒绝。完整性核对、结构化数值精确复算、覆盖与叙述核验原门不变。

指令一致性回归以真实上传CPI驱动原API，兼测一般资料仍可用原payload；补查指令不续授权或改变Host状态。真实FOMC错字段/错误基点工作簿保持拒绝，沙箱错误不通过自动导入、猜参数或扩大权限掩盖。

显式算式仅允许有界数值AST的加减乘除及百分数，无eval/名称/调用；整数精确、十进制按写明位数ROUND_HALF_UP展示核对，原结构化数值门仍精确。报告链接只由Host实际归档哈希生成，来源/数值未核验不被算术匹配覆盖；附件下载不受报告链接拒绝影响。

当前 SDK 的新增 read-data 精确列出 research_helpers.py、research_report.py、research_report_plan.py、research_report_calculations.py 和 NotoSansSC-Regular.ttf；资源/字体目录只有literal列名权限，绝不添加包父目录或仓库subtree。拒绝软链、多链接和非规范路径；旧会话副本不写。Native回归验证新旧会话所选格式及旧默认交付及新增独立审计附件、SDK只读、未列__init__.py/父service.py拒绝以及既有网络/fork/文件/预算门。原venv读取合同保持，不能把固定SDK位置用作任意宿主路径参数。

派生配方不接受literal value/unit/quote/source；操作只取有界实际原始业务观测，单位/期间/同指标family、零分母与重放scope分别校验。Host评分不信任SDK缓存，独立从原始字节重算后才交原identity门。格式缩减由冻结要求确定，不信任模型metadata；可预览下载不等于通过。新成功测试只认证受控数字合同，原题全文的叙述/缺证据仍保持incomplete。

网页正文的 scope 和截止日不能经上传别名绕过：服务来源清单、source_context、observations、业务索引/快照及 quality_result 共用会话内 Host provenance 分类，web 禁用时不生成网页观测；启用时保留原 as_of 并走原日期门。跨会话相同文件名不继承 provenance；损坏登记不授予上传身份。端到端回归覆盖真实 Host 落盘、关闭 web、未来日期、同前缀合法上传和跨会话隔离。

数据配方仍在既有 script 权限内执行：未知/歧义观测、外来绑定、额外字段、超限、错误单位/算术/父来源继续拒绝。所有分析和控制建议保留在 Host 评分正文，不能藏入工作簿绕过；独立算术一致仅证明计算和展示，不证明公式语义或外部真实性。质量扫描修复同期间多条已核验声明的误报：先删除全部通过原 _verified_claim 的完整原句，再清理期间；数值、期间、单位、引用和缺口判据不变。新增错误值/单位/期间/原句/额外数值/额外分析及双重写入恢复失败回归。

隔离设置页仅回环地址，单次grant兑换HttpOnly同站Cookie并验证Origin；凭据保存与执行评审分开，未获执行评审禁止预约。Keychain值仅到client私有管道/内存；Flash固定ref只读，Lite命名空间独立。缓存重绑定从已验证原始pyc构造manifest，末次扫描只作相等检查，竞争出现的未知文件不进入删除许可。

公开正文工具拒绝调用方任意 URL、凭据、正文与宿主路径，只取当前原生搜索登记的身份。每跳只允许 HTTPS/443，无认证、Cookie或代理；解析全部 DNS 后拒绝私网/保留/多播地址，连接固定数字地址但 TLS 验证原域名，最多两次跳转。响应限2 MB、提取文本20万字符，只接收 HTML/纯文本，不执行脚本。有限读取进程有总时限，超时及取消均 kill/reap；取消前到的墓碑阻止晚启动，同一 call_id 不重复取证。tenant 两个回调仍强制实例私有 key。

正文 SHA/身份/期间、笔记链、覆盖摘录和独立数字复算门不放宽。已检查版本的真实字节与归档/回执精确绑定；未检查或回退版本不得继承其他版本质量。旧报告、完整性错误、未知活动继续 fail closed。

本轮失败样本回归包括：FOMC父来源/观测ID混用和映射不一致、微软非空分隔行/列表单元格、CPI前月与百分点、NIST原句遗漏。负例保留未知来源/歧义metric/非有限数/否定或不完整同比段落/伪造投影拒绝。原Host质量规则不变，真实模型的工具错误、未核验分析与下载状态须另行实测，不能从离线helper成功推断。

resources/research_evidence.json只含当前允许上传资料的有界实际派生，使用既有NOFOLLOW目录fd和原子私有写入；整包≤256000字节。SDK核对task/contract、普通单链接文件和大小；Host判定不读取此副本，篡改/旧回合/外来观测不能据此通过。不存在跳过未核验中文分析、删除missing或增加补查预算的路径。

业务证据helper只解析调用者数据和计算，不联网、读凭据、写可信observations或覆盖质量状态。独立Summary展示舍入策略不能传入Host；非有限值、重复键、公式、伪造身份/观测及真实缺口继续拒绝。资金方向、宏观表头和治理来源还需对实际官方原文独立审查。

Host业务适配只读取当前会话允许的完整小型UTF-8输入，严格绑定原文表块/列顺序、肯定决议句、完整所选记录及用户根/会话/任务/冻结合同SHA。模型自写business_observations会被忽略；外会话、旧SHA、评分时变化、跨文件缺父引用均不能通过。原文/字符位置随观测保留，外部真实性、可用日期、中文推断与组织实施不能因规范化被认证。未知/歧义/截断布局不生成新事实；无网络/路径/代码表达式能力，原质量算法及一次补查预算不变。

calculation_evidence不建立信任，只序列化调用者提供的观测；Host仍从本会话实际输入独立复算并核对ID、数值、原句及冻结要求。伪造/外来观测、真实missing和缺失覆盖负向测试仍拒绝；helper不读写凭据或自动改写旧报告。

CSV复算只接收受限data-only配方，无eval/exec/网络/任意路径。最多4配方、8价格列、100000行、每输入16MiB；拒绝bool、非有限/极端数字、非法UTF-8、宽松截断CSV、重复表头、缺失单元格与未知字段。按规范列序用固定Decimal精度复算；每次重验全文SHA，缓存仅有界结果，隔离用户根/session/task/算法。

stage release-reservation 要求指定完整 CID/image/source 和已完成任务标识，复查原归属、停止状态与卷无其他容器引用。先归档回读原账本，失败保留预留；禁止用于 prod。

max_additional_instances只接受整数1至4（拒绝bool、字符串、空值及越界），旧默认1保留；本机显式3表示primary加3共4。Doctor仅检查私有有界无链接文件并失败关闭。容量提高不放宽逐用户数据/凭据/执行隔离，也不是OS内存限额；本机须保留主机余量，不因轻量RSS测量宣称真实重型研究已验收。

恢复端口只来自该UUID私有根内通过既有严格parser验证的DataHub/MCP控制记录；要求同一规范IPv4回环URL、私有权限、无链接及无未完原址事务。先bind预留再启动；占用失败不接管监听、不旋转控制token，日志仅记稳定错误码。

primary 原版 UI 与静态资源根由已验证 project 身份选择，不能由 URL/header 指定。AIHOT 原阅读仅对该 primary 走原 backend，仍有同源、认证及页面身份检查；不向普通用户开放此附接例外。

显式附接例外只给可信服务器所有者 primary 管理员：原个人后端保留既有能力与回环边界，不获得逐用户令牌；Tailscale 根入口经新认证网关，受邀普通账号始终绑定私有令牌保护的新 pair。绑定验证原目录 dev/inode、owner、安装与 Git SHA、归属及健康，不通过失败回退指向其他根。原实例由原监督器拥有，网关不能停用其账号或停止它。保全检查不得忽略业务 tmp/.lock 或未知链接；匿名健康不执行昂贵探测。原监督器兼容拒绝策略保持。

AI资讯自主化本轮在隔离实例接入原版API/worker与独立库，保持DSH研究执行及当前常驻内容。零调用和后续切换边界见[自主资讯合同](../../research-web-ai-news.md)。

## 私网邀请制账号与执行边界

验证启动身份不匹配且清理失败时保留归属和容量，普通和只读请求不得复用，取消期间密钥也不得通过。原生认证文件的元数据仅用于诊断，观察到替换仍须执行完整认证。

华安ETF周报新合同的报告／自动化路由只向附接原Native Host的primary管理员开放；其他用户或
管理员不能靠浏览器角色、owner、实例地址或伪造header使用该例外。转发前重验真实账号，后台运行、
发模型和定稿前再核验既有服务器绑定、数据根身份、primary UUID、enabled及admin角色。
账号库只读，未知绑定不创建替代账号库，撤权或路径身份变化保持`weekly_owner_unavailable`。
不会给普通tenant解除Office、报告Workflow或日程禁令，也不把primary凭据复制给其他根。

周报API取数仍经私有Broker准入和会话快照；厂商返回、配置身份及原始哈希独立核验，不接收模型
自报的等价／质量通过。SDK、市场日历、经济日历和同源对照未证明时阻断。规范正文、中文交付、
模板、本期工作簿和最终文件须同版本绑定；图片缓存、外链、错绑、未决提交和失败归档均不能获得
`finalized`。安全与验收边界见[周报生产合同](../../research-web-etf-weekly-production.md)。

服务器模式仅在 macOS Native 显式启用，固定一个 Tailscale HTTPS origin/Host；回环 HTTP 仅供本机开发。Tailscale 网络准入和产品账号登录分别验证，无公网注册或 CORS。账号库用 scrypt 密码摘要、随机 Cookie 令牌的哈希和到期时间；密码不进入参数、日志或浏览器持久存储。HTTPS Cookie 为 HttpOnly/Secure/SameSite=Strict，12 小时过期；未知账号与错误密码同样失败，登录失败有界限速。停用、密码重置和退出登录即时撤销对应登录态；最后一个活动管理员受保护。

固定架构文档在 opaque sandbox 中打开，浏览器不向跨文档跳转提供 Strict 会话 Cookie，因此网关在成功读取文档时另行签发同令牌、HttpOnly/Secure/SameSite=Lax、path 仅限 `/api/research/documentation/` 的 `rwb_documentation` Cookie。该 Cookie 只在文档白名单路径被接受，其他路由仍要求原 `rwb_session`；它不是新会话、不延长 12 小时有效期，退出登录与账号停用同样撤销。网关只放行固定文档名的顶层 GET/HEAD 导航，其他跨站请求仍返回 `server_origin_denied`。

认证用户 UUID 由网关决定唯一 backend 和文件根，浏览器的 owner、目标地址、Cookie、Authorization、代理头或伪造内部密钥不能选择其他实例。研究提交所需的 `Idempotency-Key` 按原值透传到已认证用户的 backend；网关不生成缺失键，也不从键选择用户或扩大请求权限。逐实例私有令牌保护后端直连；DSH 的允许内部回调另验数据密钥，浏览器不能经网关访问 internal。下载、搜索、SSE、取消和审批复用该用户既有会话与文件校验；SSE 与流式下载在撤销后停止交付，换账号旧页由页面身份标记拒绝。代理请求体有界，同源响应使用 no-store；上游重定向拒绝。

全局AI资讯不选择用户backend：gateway固定使用 `server_root/shared/ai-news`，成员仅阅读，status/control仅admin；tenant后端完整拒绝全局AI路径，即使实例key有效也不放行。未知AI路径不会启动DSH。管理复用精确Origin和页面身份，64KiB流式限额后重验有效admin，读取返回前复查撤销；浏览器凭据和伪造Node key不转发，原Node session/CSRF保持私有。共享目录与用户研究根分开，不扩大同UID隔离承诺。

每用户 Web、DSH、HOME/TMP、端口、数据、状态和系统凭据命名空间分开，不继承管理员 HOME 或密钥。服务器 profile 在 UI、API 和原生 guard 禁用宿主浏览器、Office/Wind、MCP、Hot、日程/自动化、报告 Workflow、本机连接配置和运维；文件式文档仍可用，native 文档必须在实际执行及签名回调入口拒绝。模型只允许官方 DeepSeek，不接受任意 Base URL。

**同 UID 信任限制：** 数据目录与进程分离不等于 OS 租户安全边界。首版信任固定 Web/DSH 后端和受管工具实现，研究脚本继续使用现有 macOS Seatbelt；不承诺防御同一 macOS UID 的恶意进程、被替换后端或任意插件。此模式只服务邀请制受控网络，不能据此开放公网。默认两驻留实例满时拒绝，不为容量回收终止研究；未知 PID、所有权记录或崩溃残留失败关闭。部署、原数据迁移、真实模型/来源和各平台验收必须分别授权及留证。

全文HTML转为白名单阅读树，丢弃脚本/样式/iframe/SVG/表单和事件属性，节点30000/嵌套64上限；正文图片仍只能使用上游签发路径。前端独立限定标签/链接、转义文本、仅本地sec目录跳转，不插入原始HTML。详情身份不匹配或专题合并环明确失败；摘要/部分正文如实标注。

AI资讯Host只访问已归属本机API，所有私有请求使用token，不转发浏览器Cookie/Authorization或环境代理，不跟随重定向。原引擎API额外要求原管理员session/CSRF；浏览器只可使用有限管理动作，秘密只在本机凭据库或600私有文件中接收。零调用默认关闭模型、付费源、通知，逐次预算及持久授权到期失败关闭；未知付费结果等待人工账单核对，决不自动超时释放。

正文保持惰性树与同源CSP；图片只接受本机API签发的不透明映射，有界大小、并发、时间与MIME。原采集逐跳SSRF规则保留，并拒绝aihot.news及其子域；没有外站故障回退。备份/恢复仅作用于身份核实的新独立库，进程与资源使用任务归属和锁。真实模型及生产切换验收独立，未执行为NOT_RUN。

质量工具复用内部 DataHub token、可信原生会话血缘及原工具预算；普通网页不能伪造观察证据或授权补查。Host 冻结用户要求，模型 coverage 仅提出定位。来源身份与内容分别核验；无法独立验证的定性陈述、数字期间/单位冲突保留未通过。损坏/错配产物为invalid并拒绝正式导出；旧版本以 Host 哈希锚定，不把任意自建输出目录当认证历史。离线测试不证明真实模型或供应商可用性。

Host元数据专项升级通过显式 `resident upgrade-host-metadata` 入口执行；自动兼容清单与固定登录控制器artifact保持。专项只接受预期旧版02c086b16、PR122四个已审Host Git blob及同一受管Git源中的精确最新master。控制源必须干净且通过merged PR/独立评审/三CI实际tree核验；未知模块、依赖、Store或Host内容变化仍拒绝。既有bridge完成空闲栅栏、lifecycle lease、journal-before-stop、健康和回滚；成功后才记录baseline审核并刷新安装基线，不搬迁数据或凭据。

导航写接口按模式验证现有会话/项目身份、退役状态、唯一ID与revision，持有原service锁并原子保存；过期版本409且不自动重放。项目/置顶是本机显示元数据，不授予跨模式资料引用或研究权限。问题补充内容和答案不进入UI诊断日志；跳过不是自动化试跑或权限授权。

正文搜索使用固定 DSH `7ecf564f2e09b829240c5553687223bdd1e2df73` 的显式部分搜索接口：Host 将 RWB 已创建、未删除且符合当前模式的 ID 范围传给原生层，再与原生列表可见范围取交集。响应必须包含完整范围内的 `unavailableSessionCount`；Web 返回 `unavailable_count` 并在零命中时仍提示部分历史未搜索。旧格式源记录保持不变，不授予恢复执行；I/O、损坏及取消仍失败。未升级的旧接口缺少覆盖信息时明确报错，不假称搜索完整。

resident 仅在本机明确安装后生效。固定控制器 artifact/目录身份/进程归属与精确端口，
按 EX admission → lifecycle lease 顺序切换；HTTP 用户写操作、研究提交及自动任务均参与共享锁。
journal 存在时崩溃后仍拒绝新写入；恢复失败保留 blocked。日志不含凭据或提示词。
GitHub 合并事实、matching review、本地完整交付及三个工作流实际 checkout tree 均须匹配；
成功的旧 SHA、其他树、未分类路径、依赖/迁移/控制面变化均不放行。
不改变 FileVault、Keychain、Tailscale 成员/ACL，不启用 Funnel，不自动安装新依赖或迁移数据。


正文搜索先验证独占Runtime归属，再调用固定白名单session.search；严格校验20行/240码点响应并过滤RWB未持有、未成功创建、已删除或模式不符的ID。没有第二正文库、跨会话上下文注入或隐式研究；查询/片段不写日志。UI只临时保存当前明确搜索结果，关闭/导航立即清空并拒绝迟到响应。

Claw试跑授权不交给模型：只解析句首祈使、实际任务名/精确ID、配对引号、可选当前版本与有限附加约束；引用、解释、条件、否定、其他任务或版本漂移拒绝。扩大可识别的明确语句不改变批准的工具/资料/输出范围。Automation错误仅传播固定稳定码，原4KiB、JSON、正则、重定向拒绝、取消与无自动重试边界保持。

每轮资源收尾只接受同任务归属、已登记目录身份和白名单类型；删除前复查Git跟踪状态、inode、进程及容器引用。未知ignored数据/其他任务/未归并提交仍拒绝。构建器维护持有rwb-docker原操作锁，验证单节点/endpoint/卷与实例绑定；不得用同名Buildx重绑定清理远端或其他实例。in-use记录由BuildKit保护，内存门或恢复失败即blocked，不绕过原Git可恢复备份和审查门。

Native 可通过 `RESEARCH_WEB_PRIVATE_ORIGIN` 显式信任单个精确 Tailscale HTTPS origin。
默认 Host 列表不变；指定域名仅接受 HTTPS、默认 443，Host 与 Origin 必须配对。
仅根路径 `/` 的用户触发顶层 GET 文档导航可从外站进入：mode=navigate、dest=document、
user=?1，且 Origin 缺失或与本站一致。显式外站/null Origin、跨站 API/静态资源、
iframe/后台请求不获得此例外；原文档/OAuth 专属导航例外保持各自边界。
X-Forwarded-Host 不授予信任；可信回环代理的协议由 Uvicorn 原有 proxy-header
合同确定。无效配置仅记录稳定错误码，不回显输入。私有 DSH/DataHub 认证和 CSP 保持原门。
操作安全清单：确认代理仅在 tailnet，Funnel 关闭、成员获准、客户端无私网域名代理劫持；
单个 RWB 实例不提供按 tailnet 用户划分的研究/凭据权限，获准设备具有同一实例权限。
配置、认证、证书、跨设备 HTTP 与真实 SSE/模型是分别验收的状态。

2026-11-26 静态资源响应压缩：主应用挂载 Starlette `GZipMiddleware`，只压缩大于 1KB 的
常规响应。该中间件默认排除 `text/event-stream`，实时 SSE 流、认证 Cookie 处理、CSP、
同源检查与 Host/Origin 边界均不变；压缩发生在应用层，不改代理信任或 TLS 合同。
`test_static_delivery` 的 gzip 用例同时断言响应头与实际压缩率，防止只加头不压内容。
真实浏览器 LCP/FCP 与跨设备 SSE 长连接未因此验收，仍 NOT_RUN。

数据型Word子执行不导入会初始化旧设置的日志facade，避免只读镜像根目录写入和开发.env
读取；沿既有report_documents的标准日志进入父进程日志。隔离进程禁用core模块仍能
生成并重开Word，这是无旧配置/模型环境依赖的反例测试，不是新增模型验收。

schema21周期报告由唯一Hot任务领取：私有bootstrap选择已安装产品Python，只执行固定
hot_periodic_report模块，以有界stdin传冻结资料；25秒、SIGKILL/取消与8MiB输出硬门。
该模块复用brief_docx/report_documents，不加载DSH、读取模型凭据或对外发送。子执行MD/DOCX
与hash先存不可变PG表，再由hot.brief专用controller事务与领取/队列共同完成；其他任务继续
使用worker角色。未知完成恢复复用既有子执行回执，旧租约、计划改版或停用拒绝晚到提交。
reader只能有界分块读已保存报告，Host复验固定metadata、完整长度和hash；GET不重新执行。
研究联合ZIP同时限制含metadata的展开总量与实际ZIP大小。新PG inventory哈希直接使用
数据库JSONB精确文本；未标记的旧JS数值hash无法证明精度，保留旧档并明确要求原库重备份。

字体兼容不扩大sandbox：getcwd、network connect和未准入资源依然拒绝。chinese_font_path
仅由模块绝对__file__定位打包字体，缺失或alias固定错误退出，不扫描其他宿主文件。
非2xx错误摘要只取4KiB JSON中白名单code，redirect立即拒绝，流读取/清理不超过原超时信号；
scope拒绝仍deny且不登记资源，只追加安全missing.code摘要。准入快照只是提示，不能覆盖实时guard。

外部资料取数只使用登记的固定 endpoint；认证请求必须为 HTTPS，检查在读秘密前执行。
HTTP 认证来源保留目录和 `credential_transport_blocked`，不以配置完成冒充可调用。
秘密不得出现在原始响应、解析后的数据、日志或会话快照中；测试仅使用合成凭据。
兼容模型的传输实现不替代 endpoint/model 的工具验证，未知组合保留未验证准入。
脚本结果仅在可解析且明确 status=completed 时标为完成，未知和损坏结果失败关闭。
推理块必须在正文或工具块开始前结束，取消和后续非法推理保持原失败语义。

评价器不信材料hash格式或自报official：核对完整冻结row、目录主体/origin、packet完整材料字段与response/packet指纹；跨partition主事件/ID/URL及参考URL泄漏拒绝。生产候选历史重叠单独披露，不改真实回执以制造独立性。没有独立人工金标准，不输出accuracy；source-review-only案例模型NOT_RUN保留。

日期纠错使用原同源/显式动作/UUID/expectedRevision及签名controller权限。Python发送前验证真实日期、时区、精度与引用shape；Node核对版本在当前事件并与原文quote字面匹配，权限/owner和旧PIT合同不弱化。日期依据文本转义，日志不记录正文。真实PG覆盖worker拒绝、旧版未知、自动保护、撤回解锁和无效引用不落盘。

分页拒绝跨origin、非HTTPS、凭据、fragment、循环、多next和重定向；三页各4MiB、整轮25秒，不复制SDK/Key，不增预算。真实PG测试覆盖后页HTTP失败/水位保留、顺序排空和事务中断回滚。

来源UI的permission旗标只作提示，Node在新激活写入前核对实际config列UPDATE权限；真实PG revoke反例确认拒绝新请求且保留旧回执读。表单不接受URL/凭据，文本转义，显式checkbox+有界理由才激活；SDK/model权限不变。真实组件浏览器保存及审计核对、错误console0通过，不替代完整安装/镜像验收。

source.configure的useCatalog只接受严格true及非空有界理由，绑定DataHub同ID/同operator，拒绝URL和其他adapter。controller新增sources.config列UPDATE，普通worker仍无该权限；条件版本/审计/owner双检保持。真实PG覆盖错误operator、旧owner、UUID重放、目录不可读时缓存复用、落库指纹与大整数/旧版本不变。升级先停止setup，新镜像和MacCI须另验。

Hot周期aliases去除旧Automation feature guard后仍调用相同Hot query/body/user-action及签名controller合同。关闭旧Automation时GET/POST Hot适配不访问旧服务，原Automation GET仍404；无动作POST403、明确动作POST200和Hot503传播均有回归。不得为修复Hot页面而启用旧scheduler或扩大预算。

pre-AES例外只在显式stage replace的两次owned验证内使用，要求ready账本、停止原容器、精确四挂载、无RWB_MODEL_环境和旧镜像无加密标签；新镜像须AES。普通owned继续拒绝缺密钥挂载。运行中、已AES镜像、模型环境、projection变化及initializing反例均拒绝并且没有Docker rm调用；26项本地回归通过，不冒充实际容器验收。

处理选择接受最多20个唯一材料UUID并小写归一化；省略/空列表保持默认范围，不授权费用。现有预算、发送回执、owner/领取租约仍为硬门；旧代次不能调度，超过正int32优先级范围拒绝。真实PG测试核对未选择积压原ID/状态保留、重启仅领取所选材料和零模型调用。真实Native处理沿已明确使用的原安装固定凭据桥接，不复制密钥，隔离home未配置的失败单独保留；不外推为Docker模型验收。

关注和周期计划仅controller获得INSERT/有限列UPDATE权限，worker只读这些表。计划不接受模型、工具或外发配置，周期run不接收用户SQL。固定输入/选材与审计不可改，发布前后核对当前claim和计划，慢写期间租约过期须整体回滚；空窗口/取消终态也复核领取。非法日期偏移、时间下溢、未知配置和非严格布尔/整数拒绝，凭据与控制key不进入页面、审计或产物。

研究页面prepare/execute经现有同源API及X-Research-User-Action提交；GET不调用执行。选材必须属于当前冻结简报且唯一、有界。缺失/未知响应不清除原请求，过期响应不覆盖新视图提示；服务仍校验会话归属、快照hash和固定问题绑定。接口替身测试不算真实付费执行。

已启用Hot模型的同项目私有配置才选择官方零重试；非法配置不探测凭据或阻断基础Web。
正式执行先PG登记、再既有send，失去受理回执只查原生marker。未发送取消必须停止态、
迁移owner、匹配instance/token和无发送/回执证据；未知发送不退款。真实PG和否定用例覆盖。

Hot流桥核对私有key、owned Runtime和Store/PG归属。prepared单发、未知发送不退款，
回执先存后输出，迟到取消及逐块回放检查signal。大帧/HMAC/稳定错误码有真实loopback测试；
真实厂商研究和安装CI尚未执行。

AIHOT阅读组件继续转义标题、理由、标识和版本文本；快捷频道/排序校验现有范围后仅GET。
新筛选请求清空旧列表/分页，过期成功与失败都由generation隔离；没有可续页时拒绝more。
视图不获得控制key、不创建任务或研究。外部页面模型榜等非开源模块不伪造可用状态，
原站blocked/567记录为未取得视觉证据，不通过绕过浏览器/网站保护补造验收。

研究预算预留与不可变 call/attempt 映射在同一 owner fence 和 PG 事务内提交；只由
控制角色插入映射。已有结果按原 attempt 复用，不受后续日期或 run 终态影响；取消或
缓存指向其他 attempt 时拒绝，不通过相同 callId 再扣费。实际 LLM 流尚未接入该边界，
因此不宣称已约束正式研究费用。Native route 继续经固定 ref 的只读凭据 seam 解析。

research.model五项私有操作只接受控制key，核对run/session/call/ticket/scoped budget；
发送前的运行状态与价目检查和预算dispatch处于同一owner事务，终态竞争不能准入新发送。
回执可跨日恢复，费用由服务按冻结价目计算；实际DSH流桥尚未装配。大帧只用于receipt输入
与reserve缓存返回，仍受签名、权限、实例/模式/代次、连接、时限及1MiB业务回执上限控制。

Hot 阶段一内部服务使用仅回环可达的签名消息：请求/响应均以 HMAC 验证，key 不进入消息；
校验当前实例、模式、代次和操作权限，并在真实数据库代次变化后拒绝旧端点。响应在编码前
检查凭据反射，限制绝对时限、帧大小、连接与在途数量。读取入口暴露状态/来源/任务投影，
不暴露 SQL 或凭据管理。配置入口拒绝 alias、FIFO 和非私有存储；未知参数不回显输入。
Native 管理器在发信号前核对 PID 启动身份与 launch nonce；受管 PG 恢复前核对标签、卷、
固定镜像和回环端口。角色不得重叠，已有 schema 所有权先于迁移检查。Keychain 持久化、
完整产品安全与跨模式验收仍待验证，测试通过不表示跨平台已验证。
归档按当前实例 key 认证，并验证实际传入恢复工具的 Buffer；禁止覆盖现有 schema。
容器内工具具有 deadline，失败后按唯一 application_name 取消对应 backend；无法确认的
结果保留 outcome_unknown，不能伪称已回滚。Python 中断也信号回收独立 Node session。
HTTP 采集限固定 DataHub catalog 来源、禁止重定向、限制时限与字节；解析不获取原文中的链接。
pg-boss 监督仅由控制角色执行，增加 job_dependency DELETE 与 version.monitor_backoff_on
列更新权限，并在启动前检查。普通 worker 不能修改版本编号、迁移或运行身份。
Native stop 识别 zombie，TERM 后 argv 暂变只观察，最终再核对身份，拒绝对变更 PID 升级信号。
新增 `source.configure` 仅允许控制 key，拒绝读取 key；校验请求 UUID、配置版本和固定参数。
普通 worker 无 enabled/frequency/config_revision 更新和 source audit 插入权限；审计不能覆盖。
客户端不能认证或完整解析操作回执时显示 outcome_unknown 并保留原 ID，禁止伪报成功。
累计模型额度由迁移所有者显式授权；worker 只更新计费字段/尝试状态，无授权插入或额度改写权限。
预算、发送和回执已做真实 PG 竞争验证；实际 provider 上限、秘密反射防护及真实费用未验收。
DSH text adapter 必须使用零重试 prepared call，并在保存前做同步秘密安全过滤。
固定验收入口已装配每日准入与任务累计额度；正式 Web/worker/研究装配仍未完成。
Native credential 服务只允许固定模型 ref，拒绝写入/记录操作与环境回退；解析后 JSON 字符串和键也检查反射。
验收先核对原 PG 容器/卷/实例身份，再迁移，不能接管同名的外部 schema。
Native CLI事件查询只用reader key，配置/纠错只用controller key。廉价结构、字段范围、UUID与
JSON非有限数/编码/大小校验先于控制凭据查询；Node仍负责版本、归属、来源和图完整性。
回执须确认标题锁、频道集合、合并canonical目标、移动材料移出/移入和保护，不能只凭revision
宣称成功。不可信、不完整或迟到响应保留UUID为outcome_unknown；已知版本冲突明确拒绝。
测试父Python退出后通过独立身份核验的Manager.stop回收Node；不是系统Keychain或跨平台证据。
Hot Web复用本地Origin边界；控制正文必须有明确动作标记且先过字节/类型门。桥接不开放任意
操作/SQL/路径，凭据按当前模式选择。超时线程保持容量，关闭后二次检查拒绝等待中的写入。
UI转义原文并限制外链协议/无userinfo，持久选择与详情cutoff防跨页混合；未知写入原参数重放。

预算新增不可退款预留：调用失败或预先取消仍扣票，迟到响应不能延长期限。旧政策 2026-10-10 到期，当前真实时钟拒绝；不得自动刷新费用、日期或旧账本。截止通过固定 SDK 公开 Agent.cancel 中止已绑定的原 transport signal；原生 loop marker、会话身份和当前 owner signal 均校验，陈旧 timer 不能取消下一轮。供应商远端计算是否停止仍不由本地 abort 认证。历史时钟夹具只验证机制，真实模型和其他平台仍未运行。

研究工具边界仅新增精确 `todo_write`，仍要求启用研究及 Agent 归属，沿用48工具/4子任务
预算；相似名称、任意 shell/宿主文件和既有拒绝项不得随 Todo 放开。计划正文来自原生日志，
UI 转义显示，项目日志只记错误状态/事件计数。无稳定 item ID、缺回合或序列缺口不猜测身份；
坏数据不保留完成清单。Todo 完成、研究终态和文件交付各自独立。真实集成使用测试私有根，
不触碰生产 runtime、秘密或付费模型。

私有凭据模块使用项目已配置的标准日志 handlers，不加载会创建全局目录的 Settings。
隔离导入测试拒绝 core.settings 导入；实际只读镜像中的 bridge 仍须独立验证。

Docker 模型后端使用已有 cryptography AES-256-GCM；主密钥独立随机生成并在业务运行时只读挂载。
密文 AAD 绑定稳定实例身份和固定 ref；无环境/旧文件/Keychain 回退。权限、alias、篡改、
错误主密钥和中断写入须失败关闭；真实生成、重建后生成与合成隔离分别验收。

ETF工程模拟沿原同源/回环边界，只有显式用户POST；工程上传不提升DataHub或receipt-gated Skill权限。
SQLite参数绑定、私有叶目录、8MiB输入/结果预算及100次运行上限限制本地存储。同UID可改产品根的
信任边界未被声称解决。真实数据闭包、算法比较、完整门禁、浏览器和安装CI分别验收。

Markdown预览仅将响应类型转为`text/plain`供浏览器显示原字节，下载类型保持原状。文件读取仍通过原会话归属与目录FD校验；预览保留无同源权限的sandbox、原CSP、nosniff和无referrer，不增加脚本、HTML转换、外部导航或任意路径读取。

RuntimeMode 读入共享祖先时，初始 stat/open 与后置验证统一比较 dev/inode/mode；祖先替换、符号链接或权限变化仍拒绝。立即私有父目录继续比较完整元数据，UID、0700、文件0600、链接数与FD验证均保留。确定性回归允许无关 sibling 创建/删除，拒绝祖先替换、符号链接和私有父目录变化；该修复不变更系统配置或权限。公开活动证据的32KiB上限按 UTF-8 字节计量，数值字符串保持类型。

研究型 Automation 的模型目录与执行期批准工具同时受限，未知目录或执行快照失败关闭；执行追问不得通过恢复草稿扩大范围。公开工具证据使用共享预算、深度和节点上限；递归秘密字段、认证/Cookie 头、带引号及未闭合凭据先脱敏再截断，transport error 同样处理。测试只用合成秘密字面量；数值型字符串答案保持类型，脱敏不丢失合法确认历史。

Claw 研究任务的确认卡展示模型、时间、时区、资料与工具白名单；仅明确点击后保存启用，不授予 MCP/外发权限。独立运行仅采用 SELECTABLE 工具，原生准入逐次核对任务 approved_tools；空数组不扩大权限，执行会话不能管理日程。聊天试跑必须来自真实最新用户肯定指令与匹配任务；单请求受理索引拒绝跨任务重用，未知受理不自动重发。确认更新使用预期版本，已删除稳定 ID 不得通过旧卡恢复。历史异常仅影响展示，不放宽归属、执行或交互权限。原生提问成功受理后清除等待状态，失败保留问题。

启动恢复回归固定端口选择以确定进入控制地址变更事务，保留所有原有身份、字节回滚与拒绝恢复断言；另测同地址 prepare/rollback 不改写内容、stat或journal。原生子会话归属使用固定源码实际导出的 `parentSessionId`，错误父归属、来源与非布尔活动状态仍拒绝。
模型空闲检查允许原生标为 unknown 执行模式的历史条目仅提供已经核实的活动状态；内部 activityOnly 标记须为真布尔值，默认详情和执行模式门禁不变。回归覆盖原生活动 true/false、缺失 live、外来父、错误来源和字符串布尔值，不删除历史数据。

Claw 项目只是产品索引分组，不授权任意宿主文件访问。项目成员与引用链按 `ProjectTasks.session` 的当前可见性过滤。工作流的固定版本技能须同时满足插件审批与研究包运行条件，失效时阻止发起会话请求。文件聚合校验所属会话，显式引用在复制前核对项目和普通文件身份、复制后核对哈希；接收文件使用所属目录 FD 创建，来源变化明确拒绝。
日程提出端点由原实例私有认证保护；确认/取消端点校验会话归属。模型草稿拒绝 MCP 与投递权限，不能直接启用日程。确认稳定创建键绑定内容，重复请求不得生成第二任务。
相关回归为 `test_claw_projects.py`、`test_automation_drafts.py`、`test_api.py` 和 `research_web_automation_draft_tool.test.mjs`；这些测试不替代真实模型与同平台 CI。

新管理入口验证私有管理根与记录无alias、环境/实例labels、不可变镜像、容器ID、
完整配置/挂载、网络、资源限额及卷归属后才启停/重建。Docker在start时把
`OomKillDisable=null`补为false，两者同为启用OOM killer；只规范化该等值默认，true和其他变更仍拒绝。
管理代码在只读绑定的管理员worktree中，瞬时控制器独占Docker socket；业务/dev无socket。
独立BuildKit 3GiB初始编译不足，实测冷构建借stage额度至5GiB，与stage互斥，退出停止；
入口另核对VM实际内存与所有运行容器硬上限，保留2GiB余量。未知无限额容器拒绝。
容器隔离不替代用户鉴权或任意代码沙箱；显式 Docker 模型加密文件桥之外的多人授权、
严格 Linux 沙箱、公网及其余 G2-G5 工作仍待实施。

Docker 清理只执行经预览的精确身份，并持指定 home 的现有生命周期/安装锁，复查保护和引用。
卷归档的源挂载为只读且 `volume-nocopy`，辅助容器无网络/端口；恢复卷与辅助容器有独立任务标签。
辅助镜像的未绑定 VOLUME 使用 tmpfs，避免隐式匿名卷遗留；辅助容器删除只释放自己的匿名卷。
错误与中断停止后续处置并持久化回执，日志不记录 stderr、环境、数据内容或秘密。

## 资讯雷达 · 2026-10-09

资讯适配器只开放固定目标的 11 个 GET 路由，不转发浏览器 Authorization/Cookie、不继承代理环境、不跟随重定向；请求总超时 20 秒，JSON 响应上限 16 MiB，禁止任意 URL 转发。标的、ID、分页与游标有界验证。远端内容转义，原文链接只接受 HTTP/HTTPS；既有 CSP 保持同源。未提供上游鉴权时显示服务不可用，不读取本机模型或业务凭据。

新版原生模块解析使用 `createRuntimeResolution`，每个 packageDir 必须属于固定源码或两项既有受管供应包；解析成功不扩大模块白名单。认证 bootstrap 的 source_commit 从共享 runtime 合同读取，仍验证所属进程、cwd、端口与私有控制文件。preset 注册迁移不改变固定模型 ref 的 Keychain 私有桥接，也不让模型 ref 委托回旧环境/文件解析器。父子活动状态未知时配置和提交失败关闭。

Automation 恢复不重发研究；缺 ID、未知提交和 workflow/version 冲突失败关闭。初始报告保存失败时，只有已验证 Runtime 事实源且本次确实新建的活动 Run 才允许停止；陈旧/错误引用及恢复期间保存失败不能取消既有任务。日志只记录固定事件、类型和 Run ID 摘要，不含 Prompt、文件内容或凭据。受控 macOS 进程探针只处理自建进程/临时私有根，不证明真实 DSH/model 或其他平台。

Docker DSH builder 的[下载参数](../../research-web-installation.md)仅将现有 pnpm install 并发设为 8、
单请求期限设为 120 秒；frozen lockfile、默认重试、registry、TLS、签名和最低发布时间校验保持。

停止端口等待不授予所有权：只在实际 NativeRuntime 的初始状态已确认运行、显式
stop-current 与公开 stop 成功后执行；原 Native 端口在停止前冻结。预算在停止前
拒绝 bool、数值子类、非有限、负数与超过45秒的值；巨大整数先比较界限。
等待不刷新 ForeignLedger，不重试已失败的 guard，不用 SO_REUSEADDR；结束后仍走
原 lease/scope、新状态和 CAS。日志仅固定 begin/released/timeout，不含身份或秘密。

模式切换 finalize 日志仅输出固定模式、拒绝分支与显式 allowlist 的首个 issue 代码；未知、
非字符串及空 issue 映射为 `unknown`，仍运行映射为 `none`，不输出 report、异常、路径或秘密。
严格 running 类型检查、短路、错误优先级、所有权、锁与模式 CAS 均保持原合同。
Native status 日志只记录固定 precheck/child/postcheck 阶段和固定 code，不输出子进程原 issue 或 stderr。

容器 Web 启动探测使用 3 秒单轮总期限，并裁剪到剩余 35 秒角色启动期限。
Runtime API、首页与主静态模块仍须全部通过状态码、媒体类型、正文标记与响应大小检查；
认证会话、PID 绑定、2 MiB 响应上限及精确子进程清理不因预算调整而放宽。

macOS 异根 Native 认证仅复用既有私有 launch ledger 信任模型。OS UID 的标准产品根是
唯一候选；不使用 HOME/环境 override 扩大发现、不遍历其他用户或 checkout、不读取进程环境、
认证秘密或执行候选源码。两角色必须完整且一致，相关 listener PID 集合精确等于已认证 pair。
alias、不安全 owner/mode、单角色、额外未知 listener、PID 重用、argv/start 或记录/root 替换拒绝。
Web 的 data-root 关联来自可信私有记录，未增加密码学或进程环境独立 attestation；既有同 UID
可任意替换私有内容的信任边界没有被宣称解决。只读结果不产生写 capability；实际 lease 下的
调用内 FD/身份观察才参与写门，scope/lease/controller 不匹配与 lease 丢失均失败关闭。
原同根/未知写者拒绝、认证 token/额外字段保留、精确 ID 回滚和 stopped-port-conflict 均保持。

本次 Native spawn 不以 `(role,pid)` 单独授权：scope 保留原 Popen 对象与实际 state writer
FD，publish 前后及后续复核命名记录/FD identity、owner/mode、metadata；同内容换 inode
亦拒绝。实际 start 在启动阶段只建立一次，稳定 owned-listen 时冻结完整 argv 与 exact
listener 基线；其后变化永久失效，重复登记不重新捕获。停止阶段的合法退出不授予新 writer
权限。Popen 返回后登记丢锁须收尾该精确新 child，保留原错误；未知记录或进程的普通
rollback 不发信号、不删记录，health 错误继续为主错误。普通已有实例和认证字段合同不变。

调用内拒绝是单调失效：已捕获 scope 看到未知 target 槽或不合法 own-child 退出时，统一撤销
同一个 RAM 观察；未知记录后来删除、其他事实恢复原样也不能重新授权检查或 rollback。
本次精确 stop 的 stopping/stopped 退出阶段属于预先验证的对象，不按未知退出撤销。
该失效不持久化，finally 仍清观察与 FD；下一次调用须独立取得完整当前证据。

target 槽读取的非 missing I/O 也先撤销当前观察再传播原错误；Docker 仍报告原 docker_io，
不降级为空槽。权限/I/O 恢复不能使同 scope 重新获得 mutation 或 rollback 权限。

安全拒绝与完整清理边界保留必要的宽异常捕获，逐处说明单行 lint 例外；不会为消除
BLE001 而记录异常正文或缩窄到可能遗漏失败的类型。日志 handler 失败仍返回原拒绝路径，
可选身份分类失败仍记录 `other`；验证脚本的 `check=False` 明示既有退出码断言责任。

Docker fresh-root 权限不能由 mode、manifest、venv、bool/tuple、只读状态或外来 lease 推导。缺失观察限同一 controller 外层真实 `_locked_guard` 的私有父 FD/lease/元数据与稳定 OS 事实；真实 mkdir 后首次 open/fstat 捕获并 pin 当前根身份，up 前失去分配权限。捕获后的 parent/root 身份、lease、mode 记录值、PID/端点/监听或容器变化拒绝；已有根不授予该例外。另一个 controller 不能转移 witness；外层 abort 仅在本次容器已精确退出且原 lease/根/父/监听与 CAS 一致时恢复，本次恢复不授权重试。所有 witness 在 finally 清除，原通用目录/生命周期 guard 与认证实现不放宽。

mkdir 到首次身份捕获非原子，沿用 Native/Supervisor 创建模型，不承诺抵御同 UID、可写 HOME 且不遵守 lease 的任意捕获前替换。mode 比较沿用 RuntimeModeRecord 值和逻辑 CAS，不跨读取保留 mode 文件 inode；合法同内容换 inode 不单独使 witness 失效。该边界不改变私有读取的 alias/owner/mode/no-follow 校验，也不改变安装摘要发布时独立的字节/FD 身份恢复检查。

启动认证链接不得进入普通日志。产品Node preload在固定DSH CLI之前截获stdout/stderr认证行，临时启动token只进入既有0600认证控制文件；管理器验证authority/cwd/source_commit后交换Cookie并移除临时token字段。输出拆分、错误端口、过长无换行输出均不转发认证链接；控制写入拒绝别名、硬链接、非私有或非当前用户文件。模型Key与该Host认证平面保持分离；用户录入阶段不采集DOM、HAR、截图或请求体。

macOS Native 的固定模型 ref 通过 owned overlay 挂载产品 provider，私有 stdio 桥接只允许 resolve/describe/set/unset 与所属规范化 data home。桥接使用受管产品 Python，直接选择 macOS Keyring；其他平台、未知后端、拒绝访问或进程失败均失败关闭。秘密只存在系统库和受控进程内存/管道，不进入 argv、环境、URL、普通日志或报告；只散列公开 data home 路径生成命名空间，不散列秘密。不新增通用取密 HTTP API、不复制生产 Key。合成值 Keychain 验证与真实供应商生命周期分开。

模型配置保持同源、回环与专属 Runtime 所有权检查。不回退环境、`.credentials.yaml`、项目 `.env` 或 DSH_HOME `.env`，不复制 Keychain 值到旧文件。浏览器认证的 client-connection/browser-session 与 readRecord/modifyRecord 仍使用固定 DSH 原有受控实现及独立 `.browser-credentials.yaml`；模型未配置、清除、桥接失败不使 record 接口失效。配置保存不读取旧秘密制作备份。活动父/子任务阻止凭据更新；凭据提交结果未知时拒绝新请求，不能假定旧秘密未变。最小生成是用户显式操作，不由列表、刷新、Doctor 或保存自动触发。

Docker 模型桥仅接受 owned overlay 的显式后端和私有凭据挂载绑定。Fernet 记录位于独立
`models/` 子目录，使用原目录/文件身份守卫、0700/0600 和进程锁；子目录与主密钥首次创建
串行化，主密钥不隐式轮换，密文校验命名空间及固定 ref，重放到另一 ref 失败关闭。
既有通用凭据和浏览器认证不迁移。API Key 明文只在受控进程/管道内流转，不进入 argv、
环境、日志、安装摘要、镜像或业务索引。主密钥与密文同一私有挂载，不抵抗同 UID 或管理员
读取完整挂载；不把该存储合同当作研究代码沙箱。合成值测试、配置保存与真实推理分别留证。

Docker Doctor schema 1 的 volumes 只投影固定类型：data/logs/credentials=bind、state=tmpfs；logs 为新增非秘密字段，不暴露路径，verified 仍须实际 inspect 成功，失败或缺容器为 false，查询不写目录。

`runtime_state_directory_rejected` 的私有日志在原拒绝分支记录固定原因
`invalid_type/reparse_point/unsafe_owner/unsafe_mode/identity_changed`，阶段限定
`enter/open_fd/pre_yield/post_yield`，范围仅 `ancestor/leaf`。身份变化仅列
`dev/ino/mode/uid/gid` 字段名，不输出目录名、路径、身份数值、文件内容、Cookie、
token 或异常正文。既有外层未分类错误保留通用事件；日志 handler 失败只放弃诊断，
继续原 `RuntimeStateError("runtime_state_unsafe")` 拒绝与异常传播。
该取证不放宽任何 owner/mode/no-follow/身份校验，不修复目录、不预写认证、不重试。
容器公开启动诊断仍为原五字段，CI artifact scanner 不接收此私有日志。
确定性负面测试证明日志与 guard 合同，不证明真实 Docker startup 或根因已修复。

`identity_changed` 私有事件另含 `ownership_transition` 和 `position`。
只有完整 `(uid,gid)` 从 `(0,0)` 到当前进程对时分类 `root_pair_to_runtime_pair`，
相反完整匹配为 `reverse`；混合root/runtime组、foreign GID、其他变化、无法读取进程对，
以及进程对本身为 `(0,0)` 均为 `other`。`position` 仅由检查节点与叶的关系派生为
`leaf/parent/other_ancestor`，不硬编码Docker挂载路径。分类只是拒绝后的诊断，不改变guard、
不证明具体业务写入层、不授权初始化修复；原字段和公开五字段启动事件保持原合同。

已安装生产包的发布载荷不因嵌套 `doc/docs` 名称被裁掉；Workspace 仍按 files 和目录
negative 规则选择，绝对/越界声明拒绝。包顶层开发目录/README/suffix 及任意层级 Git/cache
元数据过滤、source asset escape 和 manifest 哈希校验保留；嵌套 README 仅是载荷元数据，
不构成可执行能力或秘密读取权限。源码回归不能代替真实 Docker 生命周期验收。

根模块别名复用 pnpm hoist 的选中目标过滤与冲突检查；模块根须为规范真实目录，选中别名须
严格解析到固定源码内的生产实体，输出相对链接。测试覆盖 scope、坏生产链接、越界、冲突、
替换与资产 escape；未选开发别名不复制，launcher 不跳过私有模块校验。

Docker stop 的端口认证先于任何 stop mutation：原 status 验证精确 loopback Web mapping，
已有 Legacy 映射恢复实际端口后固定调用内 ID/image/ports；后续 inspect/status 必须一致。
错误 0.0.0.0 或晚期 mapping 改变不先停止，宿主释放等待不包含容器内部 DSH；外来占用
保留，超时仍拒绝，不删未知实例，不产生新的 endpoint 或模式 authority。

固定Compose构建独享每路2MiB预算，完整argv精确匹配，默认/metadata64KiB保留。既有stream在token/auth等行外，抑制SOCKS、userinfo、loopback及明确proxy行的传输URL，保留错误文字与普通公开HTTPS下载URL；跨chunk按行脱敏。超限精确清理本次树，不操作无关进程。

DSH builder 使用同一固定 Node stage 的本地 headers 与 builder-only nodedir，避免 node-gyp
另下载不同 headers；不关闭 TLS/签名、不改官方软件源/依赖锁/代理协议。最终 runtime 无该
开发目录或 ENV，继续原非 root、受管挂载与完整 staged-image 校验；源码合同不替代真实构建。

Docker host CLI代理允许列表：仅http/https、localhost或loopback IPv4/IPv6、显式1..65535端口，
输入≤1024ASCII字符；userinfo/path/query/fragment/control/畸形/非回环拒绝。大小写变量同时
存在须校验后相等；均空禁用，空/非空或不同值冲突拒绝。URL归一化scheme/host/IP/端口，
NO_PROXY保留合法列表顺序/拼写（仅trim元素空格），两种列表不同也冲突。
NO_PROXY输入≤2048字符/64项，每项≤253字符，仅host/IP/CIDR/*或*.domain/.domain；无URL、
凭据、端口或控制字符。有效配置追加localhost,127.0.0.1,::1本地bypass，输出有界至2074字符。
诊断/安全stop滤除无效pair，稳定warning/Doctor状态无原值；构建以实际传给Popen的同一已验证
env快照失败关闭。ALL_PROXY、DOCKER_HOST/TLS/任意provider秘密仍排除；共享minimal环境不变。

installer auto-start 只借 manager 实际持有的同一 lease/mkdir 身份，bool、tuple 或持久
marker 不能充当 fresh；root/lease/监听变化拒绝，no-start/失败退出失效。公开重执行限定
精确 owned venv/已有 marker、同脚本原参数 -I，在创建根前完成，保持批准的 HOME/Node/
代理/credential-root，不输出环境值、不添加全局包或新协议。

失败停止既有容器须重新核对精确 ID、image、installation、mount 和 launch；任一替换均
保留对象。安装摘要恢复必须匹配原发布写 FD 的 inode 与字节，同内容替换不成为恢复权限。

无 Native 环境/账本的只读监听证明须取得 alive PID、无错误的 argv 与启动身份，并复查
进程身份和监听 PID 集合；同数据根/当前 checkout 进程或不完整/变化事实拒绝。端口可连接
本身不证明归属；Docker 容器仍必须独立核验安装/image/mount/实际 mapping 和健康。

稳定 PID/argv 与其他 checkout 不证明产品写者的数据根不同：Web 环境和 DSH 配置均可能
指向当前根，可识别产品命令无该证据时拒绝；不读取全进程环境或秘密。共享判定同时约束
Native 静止与 bind retry。fresh 根只认本次已验证生命周期 lease 内成功 mkdir 的 inode，
替换拒绝，首个 spawn 前与 finally 失效；不能用既有安装目录、测试目录名或环境开关伪造。

另一个严格限于本次回滚的恢复证明要求原 lease 仍持有、根 inode 未替换、本次所有 Popen
对象已精确退出，原外来监听集合及 PID/argv/启动身份未变。未知/新增 writer、PID 重用、
root/lease 替换或本次对象仍活着均拒绝；内存基线不读取环境/配置，不记录 argv/秘密到日志。
恢复证明不能恢复分配权限；恢复不确定时保留原错误和 intent，附加稳定诊断并停止重试。

macOS 动态端口启动在共享生命周期锁内验证两模式静止后重绑成对可信origin；仅URL改变，
token与其他有效字段保留。显式占用端口拒绝，自动候选不代表已保留监听；只有完整真实健康
后写实际端点。Docker prepare-only guest必须匹配安装ID、单次nonce、不可变image、固定command、
受管data挂载与无发布端口，成功/超时均按精确ID复核并清理，未知替换不删除；不挂载真实凭据。
EndpointStore.restore仍受本次发布快照CAS和严格私有目录校验，回滚不重用旧revision。
临时guest UID映射与完整双模式往返仍待真实macOS验收，源码fixture不等于平台安全证明。

端点与成对 origin helper 已接入公开启动链，独立负面测试继续保留。端点 schema/type、Native
不同端口、CAS revision、私有目录/文件与单链接均严格校验。新 helper 仅接受 POSIX 私有权限
边界；这不构成 Windows/Linux 验收。共用原子 writer 保留旧调用默认行为，新 `strict_parent=True`
禁止目录创建/权限修复，发布后仍持有写 FD 并与路径身份对照；未来操作须再次核对身份。
端点写锁也显式使用严格父目录入口：可以创建缺失私有目录，但现存目录在预检之后变为非私有时
只拒绝、不 chmod。原 RuntimeModeStore 未传严格选项的旧调用保持原行为。

内部 origin 事务只处理 `.control/datahub.json` 与 `mcp-runtime.json` 的已知 schema，复用原 token/
URL validator，拒绝重复 JSON key、漂移旧 origin、非私有父目录、alias 与内容相同的 inode 替换。
`origin-transaction.json` 仅保存固定文件名、回环 origin、阶段及私有身份/摘要，不保存 token
或原始记录备份；原始字节仅在进程内用于回滚，摘要也不进入日志。标记残留表示 interrupted，
不自动猜测崩溃恢复。第二次写失败只有在整个 pair 仍可证明属于事务时才恢复；发布身份不确定、
foreign 替换或未知静止状态保留标记并失败关闭。commit 不要求服务仍停止，但重验文件归属。
原 DataHub/MCP `load_control()` 继续拒绝未经显式事务的 origin 漂移。

容器启动诊断只记录固定阶段/异常类别、errno 和两个子进程退出码，不序列化异常文本、
路径、命令、环境或输出。CI 仅接受精确五字段、枚举白名单及有界整数，最多保留 16 条；
未知字段或无效记录丢弃，原始日志行继续全部省略。
launcher 不再将异常字符串写入失败事件；CI 只解码 runtime 角色的固定 child 日志封装，再按相同五字段规则验证。

启动前无容器不等于启动后同project容器就是本次创建：回滚还必须验证本次随机launch label、
候选image与全部原所有权项。临时Compose overlay仅添加此非秘密标签；`--no-recreate`
禁止改造既有停止容器，未知/不可读/不匹配状态不删除，保留原失败与恢复失败issue。

Docker Desktop bind 根的 UID 映射不能替代私有目录所有权证明。Docker-only 使用挂载内
由非 root 容器 UID 创建的 0700 子目录；原 runtime_state_directory 与 File credential
backend 的 owner、mode、dirfd/no-follow 检查保持不变。新增回归覆盖启动前准备、重启复用、
state/credential alias 和不安全权限拒绝；物理 bind 映射必须另记真实 Docker 证据。

Desktop首建阶段仅凭据与产品日志两个固定缺失叶可采用安全mkdir后重新pin：父FD全程保留，dev/inode/mode
与路径一致不得变化，仅固定mount父允许root:root→当前UID:GID。已有叶、自定义路径、foreign
UID/GID、权限改变或节点替换仍失败关闭；原runtime_state与credential backend源码规则不变。

Docker 状态通过 `/state` 私有 tmpfs 隔离 Desktop bind 父节点映射，选项为
`rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=700,size=1m`。controller 有界 inspect
同时核对实际 Mounts 的 Source/Destination/Type/RW 和 HostConfig.Tmpfs，后者必需三个 tmpfs；
兼容 Engine 省略 Mounts 的 tmpfs 重复条目；任何显式条目仍严格检查，bind/volume 遮盖拒绝。
按选项语义核对 UID/GID、八进制 mode 与字节 size，拒绝未知、重复、矛盾或缺失选项。
已有认证、健康与 runtime_state_directory 的 owner/mode/no-follow/身份检查保持不变；
状态叶不再享有 bind 映射例外，也不进行文件预写或权限修复。
host state 根及其 logs 子目录必须私有且归属明确；只在正常受管生命周期创建缺失 logs，
只读查询不创建，alias/foreign/不安全既有目录拒绝，旧 runtime 内容保持原状。
Docker VM tmpfs 可能进入 swap，见 [Docker 文档](https://docs.docker.com/engine/storage/tmpfs/)；
认证每次启动正常重建不等于秘密永不落盘。真实镜像与 macOS 验收仍需独立证据。

Docker 公共 start/Doctor 必须安全读取接受摘要并按不可变 image ID 核对实际容器，不能因
共享 tag、静态 runtime label 或 `running=true` 就宣称 ready。回归覆盖摘要损坏/缺失、
alias/hardlink/超限、锁/Compose/DSH 不匹配、tag 改写、延迟健康及失败回滚归属。
合同 pin 仅放宽无关祖先内容活动，直接父目录瞬时 alias 检测保持；API/集成测试的内存
keyring 隔离只在测试作用域内生效，不降低生产凭据后端的错误传播。

构建时保留 pnpm hoist 拓扑须逐项核对目标属于已选生产图；未选开发/平台别名不复制，hoist 根别名、目标改变或输出冲突失败关闭。新别名同样进入派生资产摘要与启动前验证。

Docker 与 Native 复用固定运行合同，但部署证据分开：Docker 构建需验证完整 DSH 来源/闭包及精简运行资产清单，镜像内再以非 root 做 Web、CLI、supervisor 和健康入口检查。Compose 不向宿主发布 DSH 3081，只 bind 共享产品数据、独立日志和独立凭据目录，运行状态使用私有 tmpfs；只读根、cap drop 与 `no-new-privileges` 不是宿主系统集成能力证明。Host controller 对容器归属标签、镜像、挂载和端口做有界核对，未知实例不删除或接管。Docker 凭据目录的 Windows ACL 不能证明时返回 `docker_credentials_acl_unverified`，不得用 POSIX mode 位替代 Windows ACL。Native 保留系统 keyring。模拟单元测试与源码检查不证明真实 Docker 镜像、Windows 生命周期或第三方软件可调用；它们应在任务回执中分别列为未验证门。

一键安装只允许固定 PyPI 索引、指定 DSH GitHub 仓库和随包 CJPY 文件集；Python 锁、wheel、来源、
提交、工作树与 DSH 构建闭包任一不符即关闭失败。子进程环境采用允许列表，不传应用密钥；安装器只
修复带当前 checkout 所有权标记的 `.venv` 与 DSH 目录，并拒绝符号链接/Windows 重解析点。
Git 可保留 SOCKS 代理；pip 与 Node 只继承 HTTP(S) 代理。大小写非兼容代理变量均被移除，安全日志只
记录过滤数量，不记录地址、认证信息或原始值，也不修改宿主进程环境。
DSH clone、checkout 与干净工作树校验都只对当前子命令应用同一组长路径、换行和 Windows symlink
配置，不修改机器级 Git 配置；Windows 进程检查与 `taskkill` 均以参数数组且 `shell=false` 调用，
并在终止前复核受管命令签名。Windows Node 构建的允许列表只额外保留 PowerShell 模块、标准系统程序
目录与系统盘发现路径，供 `node-gyp`/MSBuild 使用已安装的 Visual Studio C++ 工具链；不传应用密钥
或任意环境变量。
服务启动在 spawn 前复用 Doctor 的安全化安装投影；未受安装器所有的 checkout 环境、锁漂移、
CJPY/Node/DSH 未就绪均失败关闭并只输出稳定 issue code，不以 35 秒健康等待掩盖安装错误。
后备 status/Doctor 只用标准库读取有界非秘密状态，不加载 Runtime auth 或执行生命周期操作。
后备顶层 `--help` 更窄：只输出固定命令与安装提示，不读取状态、凭据或监听端口；其他未知命令
及未安装环境中的生命周期操作继续失败关闭。
共享私有 JSON reader 对 POSIX 使用 no-follow 描述符与 0600/单链接检查，对 Windows 拒绝
reparse 并复核打开前后身份。普通服务归属须同时证明 state 签名、精确 argv、进程启动身份和
监听 PID；不能证明时为 unknown，不凭 PID 文件或端口猜测。生命周期 guard 锁串行化状态恢复；
只对再次核验为 owned 的进程停止、回滚或清理 auth，foreign/unknown 一律失败关闭。
HTTP 就绪探测直连回环、不经过代理，正文有上限；JSON 限制媒体类型、UTF-8 与对象形状。
Doctor 只输出 allowlist issue/warning，不含 Cookie、命令行、代理 URL、响应正文或模型失败详情。
Node 选择只接受显式路径、受控环境值、可执行的 Codex bundled 路径或 PATH，并在版本门禁后用于
所有 Node 构建子进程。Runtime build lock 只能由固定 commit、规范 SHA-256 与固定文件数的已验证
DSH state 原子更新；文件数必须是严格整数。POSIX 逐级使用 `dir_fd`、`O_DIRECTORY`、`O_NOFOLLOW`
和独占临时文件，Windows 逐级校验 canonical path 与 reparse point；最终文件拒绝 symlink、hardlink、
越界大小和非私有 POSIX mode。安装器在写锁前只对当前用户拥有的产品 data home 收紧为 0700，
未知 owner 或 alias 仍失败关闭。缺失、陈旧或路径不安全时 Doctor 和 start 均失败关闭。
状态命令的轻量导入只避免在诊断前加载 DSH Capability/MCP 功能图，不跳过任何归属、端口、认证或
HTTP 健康核对；Doctor 与 start 仍延迟加载并执行完整构建闭包和安装证明。
`--repair` 仅替换所有权 marker 与 checkout 哈希均匹配的环境，并保留旧目录作为回滚副本；pip
探测和 Web import readiness 都使用不含应用秘密的 Python 子进程允许列表、有界超时和稳定错误码。
首次安装写入前原子发布 `status=installing` 的最小清单，使已有 `installed` 证据立即失效；只有
依赖、Web import、固定 DSH、Runtime lock 和最终清单全部成功后才重新发布 `installed`。

Gold 与 Dollar 快照在路径解析前拒绝任一现存符号链接组件，限制为 2 MiB，使用各自严格 schema 和内容 revision，并同目录原子替换。旧 Gold V1 结构先保留为 `snapshot.legacy-v1.json`；已存在备份时拒绝覆盖。生产浏览器不导入测试 fixture，来源失败不得伪装成实时成功。Bot 上下文另设 80,000 字符上限，默认解释预设不暴露工具。

全局 Artifacts 枚举忽略软删除会话，显式访问墓碑仍返回 410；资产观察不加载或显示该错误域。恢复会话后，其真实产物才重新进入全局目录。

## 当前部署的信任模型

这是单人、本机回环部署，不是公网认证或多租户隔离方案。浏览器请求由同源与 Host 检查限制；BFF 确认自己管理的 DSH 实例与会话归属。3080 不是产品执行端，模型凭据只由专属 DSH 管理，研究脚本没有凭据环境变量。

| 边界 | 实际约束 | 核对位置 / 测试 |
|---|---|---|
| Web → FastAPI | 本地 Host、同源、输入 schema；不开放任意代理 URL | `main.py` / `test_api.py` |
| FastAPI → MCP Registry | 官方端点固定 `/v0.1`，私有 Registry 仅显式配置；认证 Registry 只允许 HTTPS，无认证 HTTP 仅限 `127.0.0.1` / `localhost` / `::1`，OAuth 端点始终为 HTTPS，客户端不跟随重定向；同名身份隔离、游标不解释、ETag 与最后成功缓存原子提交 | `mcp_registry/` / `test_mcp_registry.py`、MCP 市场 JS/E2E |
| Registry 凭据 → 系统凭据库 | Bearer/OAuth 秘密只存 Keyring `ResearchWorkbench.MCPRegistry`；索引、缓存、日志和响应不含秘密 | `mcp_registry/credentials.py` / `test_mcp_registry.py` |
| Registry 文本 → 浏览器 | schema 校验与长度限制后保存 Unicode plain text，拒绝 control/surrogate；数据层不做 entity escape，最终 HTML sink 单次转义且不热链图标 | `mcp_registry/models.py`、`ui/mcp-marketplace.mjs` / Python、JS、E2E |
| Registry 版本 → 本地安装 | 只接受固定 npm/PyPI/MCPB 目标；完整依赖与哈希、直接 argv、`--ignore-scripts`、隔离目录、最小环境、安全解包和短期摘要确认；PyPI 在解释器缺少 pip 时只允许已存在的 uv 执行同一离线计划，禁用用户配置并使用 staging 私有缓存；禁止 shell、范围/latest、钩子、隐式环境和链接越界 | `mcp_runtime/package_resolver.py`、`package_planner.py`、`package_installer.py` / `test_mcp_installation.py` |
| MCP Host → 私有安装目录 | staging、安装 payload、清单与确认令牌重放目录拒绝非目录、符号链接和 Windows 重解析点；POSIX 额外校验 group/other mode 与所有者，Windows 不将 mode 投影当作 ACL | `mcp_runtime/installation_store.py`、`package_resolver.py`、`package_installer.py` / `test_mcp_installation.py` |
| Research Web Host → 远程 MCP | 仅 HTTPS 或字面 loopback HTTP；无自动跨源重定向；OAuth 使用 PKCE/state/元数据发现/受众校验，token 只进 `ResearchWorkbench.MCPRuntime` 凭据库且不 passthrough | `mcp_runtime/transport.py`、`oauth.py`、`sdk_host.py` / `test_mcp_transport.py` |
| DSH → MCP Host → Server | DSH 只加载命名空间化声明并经私有 loopback 控制令牌代理；每次调用重核安装版本、schema 哈希、会话快照、风险和一次性审批；参数正文不进日志或审批列表 | `runtime/mcp-adapter.mjs`、`mcp_runtime/authorization.py`、`service.py` / Python 与 JavaScript MCP 回归 |
| Automation → Claw / MCP | 每个 Run 使用独立会话并锁定目标版本、内容 SHA 与工具 schema；无人值守只允许任务明确授权的只读工具，私有数据须任务级授权，高风险工具拒绝 | `automation/service.py`、`mcp_runtime/service.py` / Automation 与 MCP route tests |
| Automation → 投递渠道 | 研究/投递状态分离；HTTPS 或字面 loopback、SMTP STARTTLS、通用 Webhook 固定事件 ID/时间戳/HMAC；渠道秘密只进 `ResearchWorkbench.Delivery` | `automation/delivery.py`、`channels.py`、`transport.py` / delivery、channel、transport tests |
| 本机诊断 → 宿主 | 发现只读取标准位置/注册项/模块；真实验证须显式触发并限制目标、Office 容器内确定名称的临时文件、独立进程组和超时；Excel 使用本轮独立实例，PowerPoint 保存后按随机文件名重新绑定本轮对象，Wind 复用已登录 Excel 但只操作独占空白工作簿，且只上报验证器真正拥有的进程供精确清理；投影排除绝对路径、秘密、命令与环境变量 | `local_integrations/`、`report_workflows/workbook.py` / `test_local_integrations.py`、`test_report_workflows.py` |
| 浏览器 → 集成写操作 | 仅接受精确同源 `Origin` 和显式用户动作头；探测与授权快照只保存白名单状态字段，原子文件权限为当前用户。该边界不抵御同源 XSS 或能伪造本机 HTTP 请求的同用户进程 | `integrations/` / `test_integration_coordinator.py`、设置页 JS 回归 |
| FastAPI → DSH | 固定回环 RPC、共享有界认证控制读取、文件身份/别名检查、方法白名单、双事件通道 | `runtime_auth.py`、`client.py` / `test_runtime_auth.py`、`test_protocol.py`、`test_event_recovery.py` |
| 服务管理 → 私有目录 / 进程 | spawn 前要求 Doctor 安装事实及 Runtime build lock 通过；拒绝非目录、符号链接和 Windows 重解析点；POSIX 检查 group/other mode 位，Windows 不将 mode 投影当作 ACL，并以无 shell PowerShell PID 探针和 `taskkill` 管理受控进程树；Profile 的 symlink/junction 最终目标必须留在固定 DSH 源码树 | `service_manager.py`、`launch_runtime.py` / `test_service_manager.py`、`test_runtime_launch.py` |
| 用户 → 会话文件 | 会话归属、规范路径、安全文件描述符、有限上传体积和类型 | `store.py`、`main.py` / `test_store.py`、`test_artifacts.py` |
| DSH → 工具 | 精确注册工具集合，子 Agent 深度、并发和步骤限制 | `runtime/guard.mjs` / `research_web_guard.test.mjs` |
| 会话 → Tabbit 标签页 | 当前 Runtime 生命周期内的会话授权；发送前按所选实例实时重验可 claim 的 HTTP(S) 标签；正文仅进入绑定会话、单次消费、10 分钟过期的 DSH 内存 token | `tabbit.py`、`runtime/tabbit-adapter.mjs` / `test_tabbit.py`、`research_web_tabbit_adapter.test.mjs` |
| DSH → 公开数据 | 48 个规范业务工具常驻，注册数量不代表账号可调用数量；私有认证 BFF 入口在每次调用时按最新安全状态选源，固定来源/参数，无任意 URL、重定向或自动安装 | `runtime/public-data.mjs`、`datahub/` / `research_web_public_data.test.mjs`、`test_datahub.py` |
| 脚本 → 宿主 | macOS Seatbelt 内核约束，环境变量白名单；只读 inputs/resources，仅 outputs/tmp 可写，无网络和子进程 | `sandbox.py` / `test_sandbox.py` |
| HTML → 浏览器凭据 | 隔离 iframe，后端 sandbox CSP，无同源权限；模型 Markdown 先转义 | `main.py`、`ui/markdown.mjs`、`ui/views.mjs` / UI 安全测试 |
| 研究结束 → 交付完成 | 本任务输出基线、哈希复核、沙箱解析与重开；旧产物、附件和正文不补文件格式 | `delivery.py`、`delivery_validation.py` / `test_delivery.py` |
| 导入包 → 本地存储 | 有界读取，不 extractall、不执行；拒绝穿越、链接、祖先路径冲突、嵌套压缩及伪装可执行；图片/PDF 容器证据检查 | `capabilities/packages.py` / `test_capabilities_safety.py`、`test_capabilities_review.py` |
| 草稿 → 原生发现 | 检查元数据、调用方式、脚本哈希、已安装依赖与精确工具名；活动任务阻止发布/停用/回滚 | `capabilities/catalog.py`、`routes.py` / `test_capabilities.py`、`test_capabilities_admission.py` |
| 原生能力 → 当前研究 | 仅专属 Skill root；所有启用包检查依赖与关联版本，再复制只读资源；失效包不能在自主发现时绕过 | `capabilities/catalog.py`、`runtime/research.cordis.yml` / `test_capabilities_native.py`、`test_capabilities_review.py` |

包管理后端最近完成 233 项完整 research_web 回归与两轮限定修复复审。真实 UI 已完成对话产物创建/审查/发布/新研究调用/HTML 下载，以及手动导入/编辑两版/停用/回滚/导出；Workflow 与全轮交付检查另行记录，不由这些结果推定。媒体容器检查不是恶意内容证明，静态 Python 检查不授予额外宿主访问或网络权限。发布暂存失败保留草稿与旧版；无法确认恢复时维持 pending 并拒绝继续，不悄悄抹去失败。

Tabbit 页面访问授权不持久化到 Research Web 会话文件；拒绝授权会撤销适配器内的本会话 grant。`read_only: true` 只是调用方声明，不能静态证明任意 Playwright 代码无副作用；缺失或为 `false` 的调用必须逐次经过原生审批，系统提示禁止把写操作伪装成只读。claim、DOM 提取或 `finishTask(..., {keep:true})` 任一失败都会阻止消息提交，且标题、URL、正文和执行代码不进入日志。

供应包校验使用 tar 原生 POSIX 路径语义，拒绝反斜杠、链接、绝对路径和 `..`；解包阶段才建立宿主路径。Tabbit 供应目录以 Git `-text` 保持跨平台原始字节，License 与归档摘要仍严格匹配 manifest。Tabbit 配置异常路径始终关闭仍由调用方持有的描述符，二次清理失败只记安全日志并保留原始异常。

Windows 不使用 POSIX mode bit 证明 DSH 认证文件或 DataHub 私有文件安全；路径回退要求规范化后仍位于产品根内，拒绝链接与重解析点，并验证普通文件、硬链接数、大小和打开前后身份。快照的创建、原子发布与失败清理通过同一受限路径层完成。POSIX 的目录描述符、`NOFOLLOW`、私有 mode 与目录 `fsync` 保持不变。

创建会话从产物导入时只读取当前安全文件清单。已改名旧 ledger 不作附件来源；仍实际存在但不安全的固定伴随路径、读取时消失或创建类型冲突均拒绝。显式 ZIP 不吸收会话中无关 JSON。真实修复后同名包按名称冲突拒绝，未覆盖现有已发布能力。

## 验证层次

1. 协议与渲染测试验证确定性契约，不要求消耗模型。
2. 原生沙箱与 DSH schema converter 测试要求本机环境以及 `DSH_SOURCE_ROOT`；缺失时明确 skipped，不能当作通过。
3. 独立浏览器回归验证实际页面与响应式布局，不写会话或调用模型；截图必须另行人工检查。
4. 真正研究旅程由本机 Web、专属 DSH 和真实模型完成，保留会话、版本、工具事件及文件；单元测试和旧验收不能替代新功能验收。
5. 图文一致性检查只核对路径、接口、字节哈希及更新记录。人工仍需审查语义、权限和实现是否相符。
6. 本机集成“已发现”不能替代真实调用验证；Office 只有创建/刷新、保存、关闭、重开与必需结果校验全部成功才可投影为可调用，Wind 则必须返回预期的最小厂商公式结果。二维码安全验证投影为待授权；超时、权限、登录或厂商异常均关闭失败。
7. 本机验证证据的 TTL 使用包含截止边界；零 TTL 必须立即关闭可调用投影。Workbook 阶段 timeout 显式钳制为 180 秒总预算减 10 秒协调余量。POSIX 进程组清理测试不在缺少对应系统调用的 Windows 上伪执行。
8. 集成协调器同时保留最近尝试与最近成功；配置、环境或 Provider 指纹变化会使旧证据过期。公共来源最多并发四个，厂商来源串行，未获逐来源授权的收费、登录或厂商探测保持跳过。

## 当前可复跑命令

```bash
DSH_SOURCE_ROOT=/Users/leon/Developer/deepseek-harness python -m pytest tests/research_web --confcutdir=tests/research_web -q
DSH_SOURCE_ROOT=/Users/leon/Developer/deepseek-harness node --test tests/javascript/research_web*.test.mjs
python -m pytest -q tests/research_web/test_mcp_registry.py
node tests/e2e/research_web_mcp_marketplace.mjs
node --check app/research_web/ui/app.mjs
git diff --check
```

UI 布局验收：`node tests/e2e/research_web_layout.mjs`，可用 `RESEARCH_PLAYWRIGHT_MODULE` 指定已经安装的本地 Playwright 模块入口；该脚本不安装依赖、不改变当前浏览器会话、不提交研究。证据输出至 `outputs/research-web-ui-acceptance/`，日志为 `logs/research-web-layout.jsonl`。它不把截图自动标为视觉优良。

## 未覆盖的部署保证

不声称 Windows/Linux 原生研究沙箱、桌面安装、公网访问、多个 FastAPI worker 或多人协作已经验证。停止后如有内核退出异常，仅报告并保留证据，不自动重启系统。真实文件解析检查也不能自动证明财务结论正确或资料覆盖充分。

功能默认开启不放宽安全授权：Registry 仍只读，安装仍需摘要绑定的二次确认，工具仍需风险分级与会话快照，高风险仍逐次审批，Automation 仍锁定版本与无人值守只读 allowlist。三个显式关闭值均有回归测试。

2026-09-11 的格式基线维护不改变秘密过滤、授权、验证证据、文件边界或关闭失败策略。

全局启动器先进入其解析后的部署根，防止调用目录中的同名包遮蔽受审代码；显式或 bundled Node 的绝对路径继续写入受管命令指纹，ABI 变化不会被静默接管。

Method 本身无脚本、依赖、Tool 声明或外部权限；用户不能创建或导入 Method。内部
`rwb_record_method_use` 仅接受固定方法 ID、语义版本和四种来源，拒绝额外字段，并在当前可信会话
目录以有界 no-follow 记录保存。测试覆盖越权字段、符号链接、解析冲突、上限、不可用版本、必需
缺证据阻断和推荐缺证据降级；真实研究质量仍须由独立 Research Evals 验证。

## 2026-09-23 重启与目录读取验证回执

非强制重启的活动门禁现在以已认证 `session/list` 为唯一 DSH 活动事实，任一运行会话都会失败关闭；
未认证、无效响应或查询失败均不得降级为“无活动”。目录刷新使用一次父 `session.list` 加全部合格
父作用域 `subagent.list`，50 个父会话的扇出并发不超过 8。只有已创建、存储为 `running`、原生父
会话与全部子会话均空闲的陈旧行才进入 `detail()` 恢复；恢复也受不超过 8 的上限、保留目录顺序，异常
或取消时取消并等待所有未完成任务后才传播。未创建、原生运行或子会话运行的行不恢复。该变化
不放宽会话归属、文件、能力、Tabbit、Automation 或外部访问权限；真实生命周期与浏览器验收仍待
本轮后续外部门禁，不由本地契约测试代替。

## 2026-09-28 Windows 进程所有权验证回执

Windows 停止仍先验证产品状态文件、PID 存活与命令签名，绝不按端口或任意 PID 清理。仅非强制
`taskkill /T` 失败可进入原有 `/F` 升级；强制失败继续 fail closed。该修复不扩大文件、凭据、网络、
会话或本机软件权限。

启动handoff不能以DSH_HOME父目录推断独立state位置。Node preload接受launcher明确的state绑定；消费方验证私有目录/文件、authority、cwd、固定commit及PID，秘密只进入脱敏集合和受控Cookie交换，独立健康检查保持只读。

## 公网部署预留决策（阶段6，仅设计）

原单用户模式的 owner 是本地实例及其 canonical data home；它不是 tenant 身份。新增邀请制服务器的已认证账号边界见本页开头，不等同于公网多租户平台。连接、秘密、缓存、快照、任务的归属须由后端受管目录和会话绑定确定，不能由浏览器提交的 owner 标识授权。DataHub 连接服务按实例路径后缀隔离；旧全局秘密不自动读取或复制。

未来公网任务必须先引入经服务端认证的 user/tenant 归属，并逐次校验连接、任务及缓存权限。公开可访问数据不等于可再分发；项目获准共享与用户商业私有数据须分别记录许可，私有及派生结果不得进入跨用户共享缓存或模型上下文。向所选模型服务外发商业数据须有独立数据外发授权。

远端服务 API Key 与用户电脑的 Wind/Office 登录会话是不同授权主体。公网后端不扫描或控制浏览器所在电脑；远程本机能力须另立身份验证、限定白名单、超时、撤销和设备所有权的桥接任务。

新增公网端点配置前必须确定 TLS、鉴权、DNS/重定向及 SSRF 规则，对环回、内网和跨用户目标失败关闭；审计只记录非秘密归属与操作结果。当前继续保持 loopback/same-origin/TrustedHost，不能通过绑定0.0.0.0宣称公网已支持。

独立未来任务依次为：身份与授权归属合同；数据共享/外发许可和缓存隔离；模型端点SSRF与TLS；受限远程设备桥接。当前不实施注册、计费、多租户平台或公网监听。

## 设置闭环阶段3：当前能力范围

数据准入必须覆盖DSH tools/pre-execute及agent/pre-step产生的真实skill-invocation来源；不能仅依赖前端或提示词。最终tools/result成功后登记，未确认登记不继续执行。当前声明数据任务禁止借web_fetch、一般网页或MCP绕过；实际查询参数与dataset-specific频率/复权/单位及历史时点合同匹配。Seatbelt取消整resources/受限datasets读取，仅放行通用资源及受信响应生成的精确目录，模型不得指定授权路径。


## 兼容模型的有界传输（1B实施中）

新增一项固定系统ref RESEARCH_COMPAT_API_KEY，与原RESEARCH_DSH_API_KEY共享实例归属规则、使用不同系统账户；resolve/describe/set/unset不进入环境或文件，两ref也拒绝委托Host record路径。Host browser-session记录原行为保留。明确无Key模式不查询任何模型凭据，不填假Key或降级为ambient来源。

新文本/流式适配复用固定DSH的LlmAdapter与同一Agent loop；请求禁止重定向、最多一次HTTP发送、90秒取消/超时、输入/输出有界，HTTP200与残缺流均不能产生成功finish。连接/凭据绑定相同公共revision，实际发送前检测变更；版本不读取或散列Key。工具、图像及其它能力未认证，不能因模型ID推导支持。保存/应用及合成生成已沿产品API接通，合成链路不冒充供应商验收。

平台能力投影不降低安全门：Windows 安全文档 reader 不支持时返回 501；非 Mac 研究脚本保留严格沙箱阻断，Windows Docker 保留 ACL 未验证。能力 available 不等于 validated，真实验收在支持矩阵与任务回执中记录。

生产资产筛选不得用模糊目录名删除程序；dist/doc 运行时代码保留，全深度 Git/cache 元数据排除以及 package graph、路径 containment、alias/no-follow 与 manifest 完整性仍失败关闭。Windows ACL、严格研究沙箱和 Docker 非 root 边界保持。

Docker Desktop 初始化在固定 bind 私有叶的原完整 guard 内，用 O_DIRECTORY/O_NOFOLLOW 固定描述符对父根执行不跟随链接的相对属性同步；前后 dev/inode/mode/uid/gid 和父别名/叶替换仍完整复核。同步不 chmod/chown、不读取秘密、不增加 owner 例外；自定义目录仍使用原严格边界。

Native Hot 模型加载只引用已有持久授权范围；配置本身不能建额或重置。初始化前通过现有受控凭据桥检查 configured，缺失时不注册付费 handler。跨日定价检查在运行、预留和派发前重复执行；旧价格回执/未知尝试的兼容查询和新预留与迟到回执持同一 schema 栅栏，避免读 miss 导致重复收费。正常研究 handoff 与用户授权/价格刷新 CLI 仍待完成。

模型管理不开放 worker/Agent RPC：迁移身份、实例控制 hash、停机/过期归属与同 schema 栅栏共同准入。普通 worker 不能授权或终止，也不能把 abandoned/unknown 退回 reserved/cancelled 来退款；收到 receipt 后的 received 转换和派发后的 day_key 受数据库状态门保护。

model-pricing-import 要求显式官方核对标记和停机；不读取凭据或授予额度。只接受固定官方模型/币种及已知保守费率下限，私有定价加载不允许symlink、多链接、外部实例或坏记录回退；运行指纹阻断旧费用派发。核对标记是操作者声明，不是厂商账单认证。

浏览器真实数据验收仅使用任务原schema与预算；模型关闭、来源临时暂停和恢复都有真实状态。临时控制角色退出后NOLOGIN；元数据与凭据来源在报告标注，未据此认证SystemKeychain完整生命周期。

Hot简报冻结核心使用只读repeatable-read事务与精确版本引用；有界规范JSON摘要只用于完整性检查，不充当身份认证。Markdown转义发布者HTML与块级标记，外链仅允许无userinfo的HTTP(S)，原始判断与继承后应用版本分别呈现。日志只记固定事件类别/数量，不写原文；当前不开放浏览器导出或研究创建路由。

持久简报写仅controller可用；request与version不可变，输入严格字段白名单，发布时间窗口和资料校验在冻结核心执行。发布保留owner/代次检查，读取复验hash；350000字节输入限制为现有1MiB签名帧留余量。公开Host导出与研究受理边界尚未实现。

Hot简报Host输入在读key前验证身份、严格版本和选材边界，Node仍是窗口/归组/预算权威。预览转义发布者文本并限定HTTP(S)无userinfo外链；下载只返回经固定版本分块与最终SHA256验证的Markdown附件，无缓存。块offset/大小/总长/哈希/identity一致才接收；Unicode字节边界和后续version0拒绝有回归。

浏览器fixture在迁移/创建role前拒绝已有基线，恢复先绑定实例/role再产生效果。NOLOGIN独立于来源恢复与预算核对，即使注入审计失败也运行；收尾后的receipt保留FAIL与实际权限清理状态。实际浏览器使用临时Hot凭据backend和offline研究，不能证明完整系统凭据生命周期。

## Office 自动验证同意

设置 → 本机集成的 Office 开关默认关闭，仅明确同意后允许所属实例的 Word/Excel/PowerPoint。授权仍要求精确同源及用户动作头，只扩展三个精确 local:* 目标，其他本机目标拒绝；厂商调用仍单独确认。同意绑定私有状态根，不跨实例继承。会创建、保存、重开并清理本轮登记测试文稿，保留验证账本与阶段诊断（沙箱文件经归档后精确删除，合成副本由私有run目录按原容量/期限保留）；不会扫描用户文档或关闭用户文稿。系统权限提示必须人工处理，不reset TCC、不修改沙箱/目录权限。超时、拒绝、人工处理或清理未知停止该目标自动尝试，关闭开关取消所属任务，冷启动不重放历史任务。Doctor只读取安全开关投影，不执行验证。

本机scope和Office同意的持久状态恢复不触及DataHub连接配置/凭据元数据；没有明确confirmed清理诊断的Office历史成功也不提升可调用，保持人工处理与停止标记。

2026-10-09追加授权收口：Office成功且关闭确认后，仅归档登记的合成文稿到既有私有验证run目录，再清理沙箱副本；成功marker移除，仍沿原16项/512MiB/24小时有界保留策略回收，不新增执行器或任意路径接口。Office开启改用页内说明、确认/取消按钮，系统权限弹窗仍由人工处理。


## 研究情报统一入口 · 2026-10-12

主导航统一为“研究情报”，本地热点与事件在 `#/intel/hot`，六个外部栏目在 `#/intel/*`；新闻/公告旧地址保留证券参数转入资产观察。旧 `#/workbench/hot` 链接保留视图/事件参数后转入本地页。两类页面共用栏目导航、主题与Host；本地版本证据和Golddata外部只读数据保持身份与覆盖来源区分，外部读取不写Hot、领取任务或调用模型。Hot未启用时，外部栏目与设置继续可用。

恢复的DOCX切片通过 `GET /api/research/hot/briefs/{brief_id}/docx?version=<固定版本>` 从签名/哈希核对的冻结输入生成并保留私有产物，复用报告DOCX生成器；导出不创建会话、不调用模型、不外发。该路径尚需完整产品/恢复验收，局部测试不代表研究闭环完成。


## Hot冻结原件的读取边界 · 2026-10-12

`research.evidence` / `research.original`仅在当前签名reader权限、实例/模式/代次和活跃owner fence内读取。请求只能指定已保存简报的正版本及1–20个明确材料ID，不能选择schema、地址、SQL或任意文件。原件必须属于该固定选择；哈希变化、失效代次和未选择原件拒绝。Host不解析原文为代码或指令，不领取任务或调用模型。清单700000字节、单原件8MiB、总量32MiB；每页最多32KiB，校验完整后才交给未来会话发布流程。

本轮真实PG/签名RPC、Host重建及DOCX HTTP是隔离凭据fixture；原两份真实简报的DOCX内核输出已验证。两者不认证实际安装的SystemKeychain、研究受理或生产部署。累计授权账本继续沿用原scope，不因接续worktree或恢复而重置。


Hot研究映射prepare/advance为controller-only，所有变更仍受实例/模式/代次与CAS；原件和状态为reader-only。预留session身份先持久化，未知结果不能自动创建另一个会话或重发付费执行。原生ID存在但cwd/本次归属不一致时拒绝采用。DataHub只允许已原生确认的匹配目标会话导入固定bundle，校验原件键/文件名/字节数/SHA与清单、截止时点；不会把材料解释成代码或用户授权。跨会话复制保留独立字节，未知暂存内容与已存在不同快照拒绝覆盖。


2026-10-13续跑：migration18允许不可变amend-tokens审计；仅停机迁移Owner及匹配实例凭据可增加已有scope两token列，次数/费用/已用值/authorization hash不变。冻结快照仅在既有capability准入通过且本会话归属/全hash核对后只读。


报告GET不创建运行、请求模型或改变预算。显式refresh须原user-action/header，匹配run/session/instance/manifest并只观察原Native回合。PG不可用仅展示未核验状态和已保存文件；旧成功回执不能认证当前变更字节。

## FinGPT 研究融合 · 2026-10-13

FinGPT 资料范围在工具 preflight、上传入口及脚本数据集 read_paths 处执行；datahub_search_web 按 web 分类。底稿绑定当前 task_id，未知来源/缺笔记链路/重复格式/哈希改变或未通过独立沙箱解析均保留缺口。报告仅检查声明章节与来源身份，不证明全文阅读或数值正确；数字结论显示需独立复核。旧任务与无效报告不会展示为当前笔记。

## 历史子会话模式兼容 · 2026-10-13

activityOnly仍逐项验证父子关联、origin=subagent及running为布尔值，不能将missing/unknown活动推断为空闲。历史mode=unknown不授权打开子历史；继续、取消和删除路径仍使用严格执行模式查询。

POSIX运行记录读取的共享祖先在stat/open与退出复查均采用dev/inode/mode及UID/GID，
允许无关sibling目录变化；直接私有parent与记录文件保留完整元数据、单链接及权限校验。
目录替换/alias/owner或mode变化仍拒绝；私有UID异常继续unsafe_path，不改变格式或端点。

PR96 与既有 Fernet 模型桥共用唯一私有 stdio 接口；默认 `native-keychain`、常规 staged `docker-encrypted-file` 语义保留，管理器仅显式绑定 `docker-encrypted` 选择 AES-GCM。两种 Docker 格式与主密钥布局独立，混合绑定或外来格式失败关闭，不转换密文、不删除旧 Key、不回退。四操作与固定 ref 保持；来源如实区分，configured/Doctor 不证明真实生成。

AES 专用模型后端在构造器的既有文件锁内核验全部现有 JSON：外层私有记录格式、完整密文封装、版本与实例身份、实例 service 与两个固定模型 ref 派生的文件名，以及相同 AAD 的 AEAD 认证。A 密文树与 B 完整主密钥/身份绑定不能被新命名空间遮蔽成未配置；未知 JSON、篡改或旁写记录失败关闭且不改原密文。正确旧 AES/Fernet 树保持可读；通用 PrivateFileCredentialBackend 仍允许其原服务/账户用途，不做迁移。

## 框架嵌入核心闭环 · 2026-10-14

嵌入资源使用 /frameworks-embed/ 路由级同源 CSP，不放宽宿主 CSP。宿主与子窗口桥接校验 origin、source、slug、revision 与本次 token，重新挂载必须重新确认；过时回执不能解锁 Bot。原生快照不回退静态 JSON；来源缺口、数据准入和固定 DSH 权限门保留。真实模型、供应商和跨平台证据独立记录。

命名模型 profile 只扩展产品固定命名域 RESEARCH_MODEL_PROFILE_<32hex>；私有 bridge 还必须匹配该用户 Store 注册项。两个 legacy 账号和原 namespace 不迁移或回填。旧 DSH ref 按服务端路由解析，端点/协议不会由浏览器任意控制执行。Docker 新 profile AES envelope 携带公开 account，启动逐项校验 filename、account 与 AAD；旧 envelope 原样兼容，未知文件/损坏/错误绑定仍拒绝。HTTP 不提供读 Key API，日志仅事件/错误码；未知凭据状态阻断生成，清除仍显式确认。

2026-10-23 资产v6封闭部署配置绑定常驻c1a260fa与已合并PR197产品eac68068；仅此配置使用固定ZIP日志读取器，旧恢复合同和严格全账号保全不变。详见[部署合同](../../research-web-gateway-upgrade.md#资产筹码与精炼布局固定部署v6)。

## 2026-10-23：长期研究档案与机会预警

新增边界为个人 SQLite 引用／pin、Prompt-only receipt 与冻结原件的逐次授权；浏览器不能自报 hash、公开时点或 passed，源撤权／损坏显示缺口，不重新取数替换历史。MCP 在真实 transport 绑定当次 token，并检查解析 JSON 键／叶子及有界文本 JSON；候选禁止 resource/prompt，未知受理继续占预算。小创 Registry 身份未核验，导入后 unsupported，真实报价／凭据／收费／部署未执行；54 仅估算。独评、离线回归、同候选 CI 与真实研究质量分开绑定，见[档案安全](../../research-web-dossiers.md)与[候选安全](../../research-web-seek-alpha.md)。


2026-10-23：v7继续固定前版c4e/产品3a62/reader5c3077及锁7c631d4f；完整来源范围、CI实际checkout、维护锁、BirthFence与保全门不放宽。旧profiles/controller/evidence字节保持；先同候选验收，再持锁空闲切换。



档案固定部署使用 `apply-dossiers`／`reviewed-research-dossiers-v1`：前版固定已核验 `5343e18d9f203a87f2d958218e4288afa527711f`，产品固定包含 PR209／PR212／PR213 的已合并主线 `1780064b712afb61ff18f2f1811650fc31fd3038`。复用原 version4 维护锁、BirthFence、Native／RuntimePool／市场及 DataHub 空闲检查、全账号64MiB业务索引与档案保全和恢复；依赖锁、DSH、自动兼容清单、凭据及付费调用保持原合同。源码、CI、实际服务切换和登录后跨会话验收分别留证，未执行的层级不标通过。


恢复包先以私有journal和摘要确认自身，再校验冻结源精确路径、属主、无符号别名和Git身份；父进程sys.path只在验证后调整，不向旧服务传递PYTHONPATH。源坏/丢失保持原围栏，不捕获后跳过档案检查；真实旧解释器zipapp子进程反例单独验证。

今日发现组合固定Native部署复用既有v4操作员、BirthFence与全账号索引/档案/模型保全，新增closed profile及同一idle内离线零后台任务门；不改变本模块既有运行节点、HTTP/数据schema、Docker/平台执行职责或DSH质量判据。新mode每次首次/恢复均拒绝启用自动化/周报日程、活动或未知执行，不通过启动账号后端取得空闲证明。Mac本机、操作员CI与实际切换/认证页面分别取证，Windows/Linux产品状态保持未执行；详见research-web-gateway-upgrade.md的今日发现组合固定部署。


2026-10-24：原始news_id不伪造event_id；关联只认本人同feed已展示事件与归档精确URL，客户端不能指定来源URL或可信Hash。prepare复读全证据和关联后才冻结，同一地址不增加独立来源数。raw批准范围绑定锁定Automation定义，已登记失效发现任务拒绝通用模型回退；旧事件上下文及质量门保持。

## 2026-10-24：Git pending 收尾恢复

Git管理面新增 closeout-recover：默认预览不fetch；执行绑定预览、v2备份实际恢复、原引用审计/完整性及资源预算，追加epoch而保留原pending证明。只处理原证明/备份覆盖的特定Codex树快照消失，未知删除仍拒绝。不新增产品服务、HTTP、依赖、研究引擎或租户权限，常驻活动任务门不变。 Python revalidate只观察退休目录/剩余任务对象，并经原ManagedCaches检查20GiB合计预算，不重放目录或卷删除；实际恢复、CI和Mac安装另证，Windows/Linux原生仍交接对应设备。步骤见AGENT_WORKFLOW的pending finalization重新核验。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

本轮最终仅交付已核实CJPY股票报价单位传播及对应回归；不新增Native部署模式。未合入、未上线的V10草稿从最终diff撤下，旧提交和CI按原身份留存，统一恢复与新组合部署由独立受审流程负责。

## 2026-10-28：T3组合包集成边界

来源选择拒绝客户端owner/rights/provider/coverage/正文/路径自证，列表不返回正文或proof。freeze重核当前授权、hash、capture proof及能力版本；只有锁内handoff_outcome=not_created才解锁编辑，404或403/409本身不是证明。capture正文与proof同事务，孤儿不降级上传；普通UUID上传保留。逐文件sandbox及Host复算不解除18个gated或原source/numeric/canonical质量门。

## 共享恢复及源路径维护（2026-10-29）

新增维护入口只预览/转移真实资格、盘点源仓库及显式归档已死owner锁；业务index与控制metadata分别有界。新主仓库仅准备，原Host/DSH、安装根、端口、账号根和原恢复事务保持，未切服务。

具体维护合同见 `docs/research-web-source-migration.md`。诊断、资格、迁移及现场恢复分别记录，旧库及活跃工作树在恢复校验前保留。

资料异步操作复用既有resident admission覆盖网络与存储发布；维护冻结拒绝新操作，不让只读查询绕开活动／保全门。绑定元数据写前和读取均限制16 KiB。stdlib公开server入口只转发通过校验的操作员origin，冷Doctor仅报告可选配置事实，不接触JWT、网络或账号初始化。0003的认证服务端profile标记不能由客户端开启；Node纯函数验证不等于上游UI或Go运行验证。

origin校验共享helper只依赖stdlib，冷Doctor不反向导入server启动模块；它与真实dispatcher使用同一限制，避免诊断读取引入启动／凭据副作用。新helper没有新增配置权限、环境前缀继承或网络出口。

仅服务模式没有内置 DSH 子进程或私有回调。Web 仍要求账户网关 Key、同源及原资料操作授权。研究写入在路由层拒绝，内部服务另以无传输客户端拒绝。需要原生质量复核的历史报告下载失败关闭。

### Research Bot 配置与执行

Research Bot 走本机内置研究和现有 Automation。私网租户、仅服务模式及 Automation 关闭时拒绝访问。
配置、启停、手动运行和移除要求同源的明确用户操作，更新和运行检查当前定义版本。
保存及编辑默认停用，调度启用和单次运行由用户分别确认。Bot 配置沿当前账号的 Store 持久化，
技能绑定保存已发布版本及内容 SHA-256，工具只使用定义批准的范围。
冻结资讯及模型输出不得提供额外权限，历史结果只在所属账号内读取。
Doctor 仅报告配置权限，执行验证保持 `NOT_RUN`，无需读取 Bot 配置、凭据或调用研究模型。

WeKnora 固定回调、客户端、PKCE、issuer 与 resource 逐项核对。Codex 和 WeKnora 的授权码、刷新令牌和撤权互相隔离。

WeKnora HTTPS 回调必须使用独立主机，跨站授权导航忽略已有 Cookie。原位主账号接管要求固定安装证明，并在原锁内确认 Native 与 Docker 静止。主 Web 子进程继承 POSIX 锁，覆盖网关先退出的场景。

AlphaDesk Node 进程只收到本轮任务、模型流结果及获准工具响应。凭据由 Host 私有解析，资料和报告访问继续受账号与冻结来源检查约束。

FinGPT 完整前端只接收固定 client 的短期一次性身份交换，真实 email 来自已验证的 WeKnora 账号绑定。RWB Cookie 不进入 WeKnora，上游仅能设置原生 OIDC nonce，完整应用仅允许精确 RWB 来源嵌入；同主机 MCP 例外只随显式已隔离配置启用，普通默认拒绝不变。旧聊天删除在原受管停止阶段、不建数据备份，共享数据和正式报告按真实引用保留；见[工作台合同](../../research-web-fingpt-workspace.md)。

2026-11-26 列表键盘导航去重：`list-keynav.mjs` 统一了「Home/End 跳到两端、方向键步进并回卷」规则，能力类型 tab 与 MCP 子视图 tab 已迁移。各自原有的边缘语义（未知值钉在 0 的行为）保持不变，方向键、Home、End 的落点与原实现逐项等价。

<!-- 2026-11-30 DataHub Phase 1 边界复核 -->
2026-11-30 DataHub Phase 1 仅在既有 Wind 七域业务目录中为 `financial_docs` 注册 `get_financial_news`（路由至既有 `search_news` → `cls` 财联社电报并补齐标准字段字典），并将 `broker.py` 既有路由白名单抽离为声明式常量；未改变既有存储、快照、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-canonical-phase1.md`。

<!-- 2026-11-30 DataHub Phase 2 边界复核 -->
2026-11-30 DataHub Phase 2 仅在既有 Wind 七域业务工具 `get_economic_series` 扩展声明式宏观序列路由表，新增 `us_dff`/`us_dgs10`/`us_cpi`/`us_unrate` 复用既有 `ext_fred` 官方公开 CSV 入口与冻结快照链；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase2-macro.md`。

<!-- 2026-11-30 DataHub Phase 3 边界复核 -->
2026-11-30 DataHub Phase 3 在 `get_stock_kline` / `get_stock_financials` 接入显式 `.US` 美股（路由至既有 `openbb` 适配器），并在 `rwb.data.configured` 下从 `tools/list` 收口隐藏旧 raw 取数入口 `rwb_datahub_query` 与 `rwb_datahub_business_query`；未改变既有存储、权限、安装或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase3-openbb-convergence.md`。

<!-- 2026-11-30 DataHub Phase 4 & 5 边界复核 -->
2026-11-30 DataHub Phase 4 & 5 将 `ext_finance_mcp` 在 `market_bars` 优先级上调至免费源之前（priority=3），新增 `index_data` 的 `get_index_kline`（复用 `akshare` 指数日线），并在 `get_economic_series` 扩展接入 `us_sofr`/`us_tga`/`world_cpi`（复用 `ext_nyfed`/`ext_treasury`/`ext_worldbank`）；未改变既有存储、权限或运行拓扑，详见 `.ai/reports/2026-11-30-datahub-phase4-5.md`。

<!-- 2026-12-03 UI Phase 2 安全边界复核 -->
2026-12-03 UI Phase 2 新增后端与前端交互维持以下安全不变量：（1）投递渠道测试（`POST /api/research/delivery-channels/{channel_id}/test`）要求 `X-Research-User-Action: ?1` 与租户拦截，外发 HTTPS/SMTP 经 `validate_outbound_url`/`validate_smtp_target` 与 `PinnedHTTPSTransport`/`_PinnedSMTP` 锁定已验证公网 IP（消除 DNS rebinding TOCTOU，`follow_redirects=False`、`trust_env=False`、拒绝环回/内网/链路本地/元数据地址返回 `422`），单渠道每 60 秒最多 5 次（`429`），异常一律返回脱敏 `502` 且不在响应或日志中记录 Webhook URL、Token、签名密钥或 SMTP 密码；（2）`POST /api/research/runtime/refresh` 列入 `tenant_policy._BLOCKED` 且不操作进程或 `3081/8088` 常驻服务；`POST /api/server/discovery-tracking/control` 严格位于网关通配代理尾块之前并受同源、`admin(request)` 与 `X-Research-User-Action: ?1` 门控，主实例 `primary_user_id` 拒绝暂停/恢复（`409 resident_discovery_protected`）；（3）`ext_finance_mcp` 校验仅执行有界握手探活，不轮换或回显 `api_key`；（4）前端所有变更请求统一经 `core.mjs` `api.request` 携带 `X-RWB-Page-User`，`FinGPTWorkspace` 等 React 组件均通过虚拟 DOM 渲染文本并过滤危险链接协议，详见 `.ai/reports/2026-12-03-research-web-ui-phase2.md`。

<!-- sync-note -->
> **2026-12-03（GJ-Research Phase 1–4）：核对 `ext_gjresearch` 凭据走本机凭据库与 SSRF/fail-closed 边界，`quant_audit` 与 `runtime/guard.mjs` 强化只读与合规门禁。**
> **2026-12-06（设置中心全 11 页重构）：远端 `http://` OpenAI 兼容端点仍强制校验禁止携带内嵌凭据/查询串/片段，且 `credential_mode=none` 仍严格限制在本机回环地址；前端 `onSaveConnectionSilent` 过滤敏感字段不落本地缓存，API Key 仍仅存于系统凭据库。**
> **2026-12-11（多租户网关防攻击与防爬盾 `multiuser/security.py`）：仅在直连 peer 属于 `RWB_TRUSTED_PROXY_IPS` 时解析最右侧非受信任 `X-Forwarded-For`/`X-Real-IP` 防伪造绕过；登录接口按 IP（15 次/分）限流并按归一化账号指纹（SHA-256 前 12 位，日志不记密码或原始输入）实施 5 次锁 5 分钟 / 10 次锁 30 分钟渐进锁定；无效 Bearer PAT 高频尝试自动封禁 IP 10 分钟；常见漏洞探测路径与恶意扫描器/搜索引擎爬虫 UA 提前拦截且绝不唤醒租户后端；已登录账号区分静态资源独立高突发通道（`/static/`、`/server-static/` 1800/分、突发 400）、常规 API（600/分、突发 150）、数据密集端点（120/分 + 5 分钟高频审计日志 `security_high_volume_data_access`）与本机桥接独立通道（180/分），全内存表有界上限防 OOM。**

> **2026-12-11-r2（非主租户独立凭据目录）：`multiuser/runtime.py` 为每个非主租户创建 `users/<user_id>/credentials`（`0o700`，位于 `research-web/` 数据目录之外）并注入 `RESEARCH_CREDENTIAL_HOME`，避免多租户后台进程触碰宿主机 macOS Keychain 或跨租户混用凭据。**

> **2026-12-13（V2 Track D M5+M6）：`mcp_facade/pit_research_bridge.py` 维持纯标准库 `mode=ro` 只读查询与缺湖 fail-closed；`mcp_facade/harness.py` 对新增 PIT 工具整数参数实施严格类型校验（拒绝 `null`/`bool`）；`scripts/pit_lake_schedule.py` 硬编码禁止向 `~/Library/LaunchAgents/` 写入或调用 `launchctl`（`MANUAL_REQUIRED`）；`research_engine/ops/decay_monitor.py` 外部推送严格保持 `dry_run / MANUAL_REQUIRED`，零凭据落盘。**

<!-- sync-note 2026-12-21-reports-studio: `agent_executors.py` 外部 CLI 执行强制 `shell=False`，API Key 仅写入 `0600` 本地凭据文件且接口响应永不回显明文；`document_preview.py` 将临时 Fontconfig 隔离在 `TemporaryDirectory` 内，保持 `runs/` 无符号链接安全校验。 -->

固定报告使用网关校验的授权连接绑定领取者。回环来源与内部头沿用改稿校验；同名执行者、其他连接和无连接上传均不能覆盖已绑定的任务。

更正取证须重验当前操作者对整篇及全部来源的权限。撤权或绑定不一致时返回 `unknown`，清空来源、引用和证据标识，禁止按可见子集判定排除。

### 报告更正与发送复核

可信更正命中直接或衍生引用、引用不明或证据不全时，暂停整份报告。领取和发前均按原账号、报告主体、定稿摘要和批准摘要逐条复核。分歧须由当前获权人针对同一排除证据签明理由。预批宽限期不延长审批有效期。

仅以原执行、渠道和尝试编号核查回执。受理与送达分级，缺失或冲突时保持待核，解除暂停不触发重发。详见[更正窗口契约](../../research-web-automation-correction-window.md)。

## 团队项目交接

验收团队交接时应并发领取同一修订并重开数据库，确认只有一个接手人。远端资料权限可能在复查后变化，实际读取、执行及投递前须再次核对，无法确认时停止。

## 自动化报告的生产核验

`ResearchService` 把账号 Store、报告管理器和服务端 `ReportAuthority` 交给 `production_window`。默认缺来源时，报告研究可完成，外发保持待核实。普通执行没有冻结目标或发前检查时也不能发送报告。入口不接受浏览器传入的绑定、分析或送达等级。

- `frozen(account, execution, channel)` 必须取回执行时唯一批准的 `Binding`。重新读取运行目录，检查实际主管理员、自动化来源、工作流与版本、会话、正式定稿原文及批准摘要。账号和执行时渠道修订须一致。外部执行器的定稿不走此路径。
- `corrections(binding)` 返回此批准版本完整更正编号，必须与 `observe` 已登记集合一致。仅经确认没有更正才返回空集合。`load(actor, report, id)` 提供未裁剪的引用及上游，`authorize` 复核当前收件范围、许可与操作者。缺证、歧义、授权变化或内容命中均停止。
- 尝试落盘前固定绑定摘要，原生传输在业务请求前再次核验。`receipt(binding, attempt_id)` 从渠道权威历史取回带相同绑定、原编号、证据编号、起始与回执时间的 `AttemptProof`。来源必须核实原尝试历史。收到响应不证明送达，查证建议不升级原账，也不恢复现场发送。服务端查证未接入时保留原待核实状态。
- 自动化报告暂停时，检查原执行和渠道的尝试记录，再由交付责任方核实。不得补造批准或重发。验证覆盖缺服务、错账号、撤权、原文变化、错尝试与连续重启。

冻结明细和回执证据由可信上游保存。本地只随尝试保存绑定摘要和意图时间。查证时两次读取都须匹配原摘要，证明起始时间不得早于意图。HTTPS 连接建立后、写入业务请求前回到所属事件循环复核授权。原渠道达到要求等级才继续下一渠道，汇总仍保留待核实状态，重启不重发。

## P1 公开路由权限与非外发边界（2026-12-25）

- `strategy_experiments.py`、`strategy_validation/routes.py` 与 `project_plans.py` 统一经 `strategy_experiment_access.py` 复核可信租户主体、网关密钥与实时撤权，拒绝未认证、越权或畸形 `RWB_TENANT_MODE`。
- `multiuser/team_handoff_routes.py` 强制校验登录会话、`X-RWB-Page-User`、团队分组与指定接收人身份，私人笔记在入库前剔除且永不出现在团队盘点或待办列表中。
- `delivery_center.py` 与 `report_workflow_routes.py` 新接的 `presend-verify`、`tracking`、`correction-plan` 与 `notifications/summary` 仅执行只读校验与聚合建议（`dispatched=false`），绝不触发外部投递。

> **2026-12-25 V3-M1 去内置化**：移除内置 DSH `3081` 认证文件与 `RWB_FINGPT_LEGACY_ENGINES_ENABLED` 过渡开关；保持本机主账号 `service_only=False` 与非主租户 `403 external_harness_forbidden` 边界，`news_center.py` 凭据解析统一走 `model_credentials.py`。
