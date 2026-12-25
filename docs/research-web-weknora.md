# WeKnora 研究资料底座与报告证据

当前研究的新冻结清单以 `document_ref` 关联摘录与文档，仅在该清单内有效。知识库、文档、版本、发布路径、原件摘要或分块摘要不同即分别保留，路径不出现在文档投影中。相同字节仍复用原件，旧清单不回写。

本合同定义 RWB 现有研究资料适配中的原件、解析、索引和检索边界。独立 WeKnora 应用使用完整产品能力；RWB 继续保留金融快照、Word 模板、Excel 底稿、正式报告、冻结证据及现有看板。FinGPT、Claw 保留产品入口，执行内核的替换按同题验证决定；确定性程序继续完成计算、图表、Word 装配和质量检查。

## 完整功能模式（2026-11-22）

用户已明确采用完整 WeKnora 功能，不再把仅管理与检索作为产品限制。原 `rwb-weknora-standard-r2` 实例已在原 Compose 操作锁内将 app 的 `WEKNORA_RETRIEVAL_ONLY` 从 `1` 改为 `0`，复用相同镜像、原卷和账号；仅重建 app，其他四服务保持原身份。应用健康通过，公开 MCP 路径由专用 profile 拒绝恢复为正常 Bearer 认证。实际配置、旧配置和操作回执留在本机私有部署目录，不提交凭据。

该模式开放上游 Agent、Skills、MCP、协作、沙箱及生成能力，实际使用仍取决于对应模型、工具和运行环境是否配置。过去已保存的知识库摘要、图谱等设置保持原值，不自动批量回填或重解析。RWB 现有用户 JWT、current-hit、原文冻结与报告范围适配继续有效；完整工作台与实时 DataHub 的接入、真实模型及金融质量验收见[复用验证报告](../.ai/reports/2026-11-22-rwb-tool-reuse-validation.md)。

## 版本、身份与证据边界

普通会话读取原文前会在上游返回后核对当前账号绑定，即使同步配置未变，重新绑定也会使本次读取失效。正式研究会话在 Native 状态检查返回后再次确认 uploads 权限，撤销后不返回原文或签发命中回执。

- 基线为 WeKnora `v0.9.0`，源码 `f17ee8a8da901bd658a4cb25f40b5fd41adbfdd7`。实际镜像必须固定 digest，核验源码及 ARM64 产物；不使用 `latest`。
- 两边独立登录，通过不可变用户及空间 ID 显式绑定。个人资料默认私有，跨空间共享须明确授权。
- RWB 继续显示自己的登录用户名（例如 `admin`）；WeKnora 登录并绑定只更新研究资料身份，不替换 RWB 登录账号。绑定成功与上游生成模型、Skills、MCP、沙箱是否配置分别呈现。
- 用户先自行在WeKnora用真实邮箱注册账号；RWB设置页可用该账号邮箱／密码登录并绑定返回JWT，原JWT高级绑定入口保留。RWB不代为注册，不以bootstrap测试principal替代用户身份；现有测试身份与样本按本轮保全方案留存，用户注册后明确切换。
- 空间级 API Key 是机器权限，不自动继承真人用户的成员撤权。RWB 适配必须核验当前身份及授权，或通过用户原生认证让 WeKnora 执行当前权限检查；不能回退到管理员 Key。
- 普通检索按用户当前权限；固定报告先锁定服务器确认的允许文档、原件版本和截止期，再检索。上传时间不代替发布时间；未知时点材料不获得历史报告资格。
- RWB 冻结实际原件、哈希、引用定位及时间证据，后续重解析、删除或重启不能重写已冻结证据。冻结是独立写权限，不扩充现有四项只读 MCP。
- DSH 官方插件是同一 WeKnora 后台的客户端，首期不把其空间 Key 直连当作 RWB 多用户报告入口。

## 历史：仅管理与检索的模型边界（2026-11-20）

本节记录当时的恢复配置与证据；当前全局模式以上述 2026-11-22 完整功能模式为准。旧补丁、manifest、逐知识库配置和恢复原件按原义保留。

本轮采用本机 Ollama 向量化，`bge-m3:latest` 的实际API已返回1024维，API模型digest为 `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`；原始manifest摘要另随现场回执保留。该实测不替代完整入库、检索和报告验证。原件留在本机资料链，云端研究模型只接收获准研究所需的命中片段。先前硅基流动免费Embedding是历史候选，本轮不自动调用它或收费替代服务，也不把不同模型的向量混入既有索引。

恢复对象是原 `rwb-weknora-standard-r2` 实例、既有固定镜像和原卷，前端仅映射回环 `18181`，启用 `WEKNORA_RETRIEVAL_ONLY=1`。私有 Compose 位于 `/Volumes/WorkDisk/Data/RWB/weknora-runtime`，不把现场配置或凭据提交到仓库。数据库冷备及隔离恢复已核对1份文档、2个知识库；原卷、原件和旧记录保留。该恢复检查不补造旧付费调用台账中的缺口，也不代表新同步、实际 Embedding、浏览器和完整报告已通过。

Ollama 固定官方 SHA 核验后的 `0.40.16`，安装于 `/Users/leon/.local/share/ollama/v0.40.16`，仅由 `com.leon.rwb-ollama` LaunchAgent 管理，模型目录为 `/Volumes/WorkDisk/Ollama/models`。服务绑定 `127.0.0.1:11434`，关闭云能力、并行数为1；容器通过内网 `11435` 代理访问，访问控制只允许 WeKnora app。代理允许 `HEAD /`、`GET /api/tags`、`GET /api/version`、`POST /api/embed` 和 `POST /api/show`，拒绝 pull、chat、generate。权重准备由已授权操作员单独完成，不开放给研究工具。

WeKnora 普通初始化向导要求 LLM，摘要默认开启，表格摘要还有独立入队路径。仓库的固定补丁链由服务端关闭入库生成增强与相应队列，并按固定允许列表拒绝生成 API；不能只凭界面开关证明零生成。当前模型、真实入库／重解析、拒绝计数、宿主调用、浏览器与业务验收分别写入任务回执，未取得证据的项目保持 `NOT_RUN`／`BLOCKED`，不能由恢复或源码检查推定通过。

### 配置模板与补丁链

`deploy/weknora/embedding-only.json` 是0001阶段的逐文档显式 opt-out API 模板，整份JSON不是API请求；其历史 `NOT_IMPLEMENTED`／BLOCKED字段不描述0002的源码状态。严格实例候选以[retrieval-only manifest](../deploy/weknora/patches/retrieval-only-manifest.json)为准，按固定release → 0001 → 0002 → 0003顺序绑定前后像与补丁哈希，再显式设置 `WEKNORA_RETRIEVAL_ONLY=1`。0001模板不能独自放行原UI上传／重解析。历史候选链的隔离验证与本轮原实例恢复分别留证，不把manifest中的NOT_RUN改写为通过。

### 原生知识库设置补丁0003与当前验证

`0003-retrieval-only-kb-settings.patch` 在0002之后增加只检索模式的原生知识库设置：先由 API 建立文档库，再从原界面编辑；首个知识库创建向导仍未支持该模式。认证服务端标记决定 profile，客户端请求不能自行开启该权限；普通模式继续校验真实 Chat 模型。补丁及前后像绑定见[kb-settings manifest](../deploy/weknora/patches/kb-settings-manifest.json)。固定 manifest 的 `NOT_RUN` 不由任务验收回填。

2026-11-06的独立上游 Node 纯函数8项通过，只证明当时的设置逻辑；原生 Go 完成编译，但测试初始化在上游 `go-m1cpu` 崩溃，两次 Docker 编译受容量门阻断。旧失败与固定 manifest 原样保留，本轮恢复、实际向量化和浏览器入库另取证；RWB 的隔离浏览器结果也不能代替这些检查或业务报告接受。

### 原生详情页上传补丁0004（可选源码资产）

`0004-retrieval-only-native-upload.patch` 仅补齐 `KnowledgeBase.vue` 详情页的上传前校验，与0003的设置页分开。只有认证的 `GET /api/v1/initialization/config/:kbId` 返回当前库的只检索 profile，才允许缺少摘要模型；未取得 profile、普通模式或切库后旧响应到达均不能沿用该例外。Embedding 与存储校验保持。补丁及固定前后像见[native-upload manifest](../deploy/weknora/patches/native-upload-manifest.json)。

0004是未应用的可选上游源码资产，不属于当前实例的必需补丁链，也不证明现役标准版的上传或零生成已通过。其离线文本／哈希检查、上游补丁应用、前端构建、真实服务和浏览器上传分别取证；此前 Lite／Vue／向量化证据不认证本次候选或 #318／#319 的运行状态。

## 本机目录同步与当前研究

账号设置绑定 WeKnora 原生用户 JWT、workspace 和一个当前可见的自有知识库，再以明确动作启用固定目录 `/Volumes/WorkDisk/Data/RWB/knowledge-inbox`。来源目录的 owner 标记同时绑定 RWB 账号根、origin、用户、workspace 和知识库；其他账号或共享／跨空间库不能占用同一目录，调用方不能改 root。访问 WorkDisk 时校验实际 APFS 卷 UUID，磁盘不可用时拒绝写入。

Host 持有现有账号生命周期内的60秒同步巡检，只恢复明确启用的资料同步，不恢复其他 Automation。两次稳定观察后上传内容快照；支持含文本的 PDF、DOCX、Markdown 和 TXT，单件8 MiB。更改文件产生新版本，仅在 WeKnora `parse_status=completed`、已启用、原件哈希及当前授权复核后切为 current；失败或解析未完成保留旧 current。删除只撤回当前入口并保存 tombstone、旧版本与冻结历史，不删除上游文档或既有证据。

固定DocReader的TXT兼容层为 `deploy/weknora/docreader/plain_text_entrypoint.py`：只读挂载后在原 `container_entrypoint.py` 的ARM／OpenSSL启动检查之后注册builtin TXT解析器，再运行原服务模块。严格解码UTF-8（可带BOM），保留文本空格、换行及原件字节；空白或无效编码明确失败，不解释链接、图像或Markdown，不发网络／模型请求，不替换原PDF、DOCX、MD解析器。兼容层的离线合同与实际容器TXT入库分别取证。

可变状态位于账号根的 `knowledge-sync/state.sqlite3`，与 `knowledge-backend/` 的不可变回执／证据分开保全。目录逐文件有界检查，只保留路径、版本、hash和stat元数据，不以整个目录64 MiB或1000文件作为同步准入。原字节仅为待上传／结果不确定的任务保留，实际查询验证原件后按SHA pin一份；发布且未被引用的副本可释放，已引用版本不因源修改或删除而释放。SQLite与历史证据使用持锁流式hash保全，业务历史总量不受整体读入内存的预算限制；写入前按系统盘10 GiB／其他写入卷2 GiB的实际余量准入。跳过清单最多128条。每轮公平游标最多处理8个待传／待解析版本并审计1个current；I/O前保存游标，避免超时或重启使后缀持续饥饿。完整枚举失败不会推定删除。临时文件忽略，符号链接、硬链接、空文件、不支持类型或过大文件记录跳过原因；不是OCR或任意格式导入器。

当前研究工具 `research_search_knowledge` 接收查询，`research_read_knowledge` 接收已有命中句柄；Host 注入当前 `session_id`，模型不能选择账号、资料库、文档白名单或写入范围。检索只召回同步清单中 current 的原件，核对原件 SHA-256、完整分块指纹和权限后发布最多8个会话命中回执。普通当前研究的检索、读取与冻结均要求同步已启用，最后一次上游请求后再次核对会话资料范围和同步状态。撤销会话资料权限或停用同步后，不返回命中片段，不新增原件固定副本、回执或冻结证据。已保全记录不变。读取仅接受同会话 `hit_id`，源变化、删除或被替代时返回对应状态并保留原命中片段。用户可明确选择最多8个回执冻结实际原件和分块，历史证据不随重新索引或删除改变。

普通会话的离线来源列表仅登记仍在当前库发布且路径、版本和摘要一致的引用。停用同步或撤回来源后，列表不再展示对应条目。离线时无法复核远端权限，因此只显示通用标题、引用标识、摘要和准入限制。读取正文与原题名须通过实时授权。上游文档未启用时，拒绝用旧命中读取或冻结；仍启用但正在重解析的文档保留原有版本提示。已保全的原件和回执保持不变。

当前资料的 `available_at`／`time_evidence` 未知，结果固定 `historical_eligible=false`、`source_time_unknown`；检索命中与冻结均不授予历史 PIT、回测或正式报告资格。质量链只登记可信 Host 回执，沿原来源选择与准入复核；固定报告继续使用下述显式批准的 scope 流程。

### L0 批量盘点和引用登记

在已绑定的固定目录内，向 `POST /api/research/knowledge/sync/scan` 发送 `X-Research-User-Action: ?1` 和 `{"mode":"inventory","paths":["报告/a.pdf","笔记/b.md"]}`。每段路径须与目录项原名完全一致，大小写或 Unicode 等价拼写不符时单项失败。每批 1–128 个相对路径，请求体上限 64 KiB。`inventory` 预览，不写文件版本。`register` 重新读取当时内容并登记，允许同步关闭时使用。仅需盘点的来源应保持 `enabled=false`。空对象 `{}` 仍为主动同步，可能上传原件。

按请求顺序返回 `items`，含相对路径、文件名标题、大小、SHA-256、版本和前序版本。`new`、`revision`、`unchanged`、`failed` 分别表示新路径、修订、已有内容及单项失败。`duplicate_of` 指向同来源同内容的相对路径，优先指向内容未变的已登记路径，原路径重放可指向自身。`counts` 和 `types` 按请求项统计，`total_bytes` 按成功读取的唯一路径合计。失败项返回 `error`，修正后可只重试失败路径。完整逐项结果由调用方保存。登记复用账号同步版本表，局部提交不撤回其他文件，原件按引用保管，不复制旧字节或改写原件。原件被外部覆盖后，版本记录不能恢复旧字节。

来源标识绑定账号、目录、WeKnora 服务、用户、空间和库。读前和登记前复核当前身份、库权限和目录归属，来源校验失败时整批拒绝。盘点与登记只向 WeKnora 校验授权，不发送文件名或正文，不触发解析、模型、证据冻结或历史资格。登记不计入两次稳定同步观察。已启用的后台同步仍按独立授权运行。作者和发布日期未知，标题仅取文件名，不能据此推断披露时间。

#### 查询与撤销登记批次

沿用同一接口与明确动作头，提交 `mode="batch"` 或 `mode="undo"`，同时传入登记返回的 `source_id`、`batch_id`。服务端复核当前来源、目录归属与库权限，不接受指定撤销路径。账号内保留最近 32 次 `register` 的摘要，包括全失败或无新增的批次。预览、旧版登记、过期或未知批次无可用记录，返回 404。批次摘要与文件版本同事务保存，含 `counts`、新增关联 `added`（相对路径、版本、SHA-256）、是否已执行撤销 `undone`、实际撤回路径 `removed`。

撤销仅撤回本批新增且仍为同一版本、尚未进入同步观察的引用。原有路径的修订、后续修订和已接管同步的记录均保留。重复撤销返回首次结果。原文件、历史版本和冻结证据保留，撤回后的旧引用不能继续解析。再次登记已撤回的路径算 `new`，版本号继续递增。独立授权的同步仍可重新发现原件。

### L1 本地文本定位

复用上述 POST 和明确动作头。指定 `mode="parse"`，传登记结果中的 `source_id` 及单项 `path`、`version`、`sha256`。只处理当前已登记且仍获准的 UTF-8 TXT、Markdown，接受 BOM。`limit` 每页 1 至 50 段，默认 20。第一页 `offset=0`，后续沿 `next_offset` 读取，值为 null 时结束。非零偏移必须是片段起点，指向空行间隔或片段内部时返回 422，避免定位漂移。每页均重新读取和复核，变更后需重新登记，撤权后不可继续。解析不改变同步状态，不把正文发往 WeKnora 或模型。

`text-lines-v1` 以空行分段，识别 Markdown 的井号标题和围栏代码块，未闭合围栏标记 `review_required`。章节标签最多保留 160 字，原文不截断，长段每 4096 字以内拆分，保留 CRLF。`start` 含、`end` 不含，均为去 BOM 后保留原始换行的 Unicode 码点偏移。`line_start` 和 `line_end` 从 1 起且含两端。用原引用和片段起点再次读取可核对 `passage_id`。该标识绑定来源、版本、方法和位置，不可独立授权。空白、无效 UTF-8、不支持的扩展名及含异常控制字符的内容返回 422。控制字符检查覆盖 C0、DEL 和 C1，保留制表符、回车和换行。仅含可打印字符的字节流按文本处理。片段不持久化，也不授予历史或正式报告资格。

### 当前命中的版本状态

读取和冻结在最后一次授权复核后比对已发布记录的库、文档、路径、版本和 SHA-256。内容相同但版本或路径改变也标为 `superseded`，仍保留原回执内容。仅有待发布修订不改变状态。已观察到的 `changed`、`deleted` 或 `unavailable` 优先。冻结摘录带 `document_version`，相同字节的不同版本分别列出，原件仍按摘要去重。归因读取要求全部引用仍为当前版本。

### 当前证据的提出者与转述路径

在用户主动冻结时，可在 `session_id` 与 `hit_ids` 外提供最多 8 条 `attributions`。`hit_id` 绑定原始依据，`relay_hit_ids` 可按顺序列出最多 7 个转载或摘要命中，原始与转述命中必须互异且均属于本次选择。`subject` 为未消歧对象名，`proposer` 为原提出者，`statement` 记录陈述，`category` 保留预测、目标、披露等类型，`stance` 为 supports、challenges 或 context。可选 `conditions` 与带时区的 `verify_by` 分别记录适用条件和复核期限。`paths` 按从原始出处到阅读者的顺序记录中间转述者，直接引用使用 `[[]]`。每条最多 16 条不同路径，每条路径至多 8 个不同转述者。标注由用户提供，尚待核实，保存后与原件一起参与内容寻址。修改产生另一份冻结记录，旧记录不变。

向 `POST /api/research/knowledge/read` 提交 `mode="attribution"`、原 `session_id` 和 1–8 个不同的 `evidence_ids`，需要 `X-Research-User-Action: ?1`。仅处理带标注的当前研究证据，合计至多 8 个不同命中。复核当前身份、会话、库、路径、版本、原件与分块后，返回原文、定位和每条标注。同步停用或任一来源失效则整批拒绝。`distinct_documents` 统计引用的原始与转述文件的不同摘要数，`distinct_originals` 仅按用户标为原始依据的 SHA-256 去重，同一研报经三路转述只算一份。不同字节的转载可能同源，数量不证明来源相互独立。转述不改变陈述类别，不授予事实认定、历史或正式报告资格。普通保全 GET 和当前研究冻结回执均不回显标注。当前研究冻结回执也不返回摘录。原件下载仍按原合同执行。

标注可附 `relation`，从 `subject` 经 `predicate` 指向 `target`，可附 `product` 和 `scope`。`basis` 由用户选择披露、多方印证、机构观点、推断或争议（`disclosure`、`corroboration`、`institution_view`、`inference`、`dispute`）。`valid_from` 含起点，`valid_to` 不含终点，省略表示未指定结束时间。`known_at` 与 `time_evidence` 保存用户提供的可得时间和依据。所有时间须含时区。

反向引用查询可传 `cited_hit_id`（64 位小写十六进制）。仅在所选冻结证据内按命中 ID 精确匹配。`evidence_id` 和从 0 起的 `claim_index` 定位冻结时的标注。`citation_role` 区分原始依据 `original` 和转述 `relay`，转述另给出从 1 起的 `relay_position`。可叠加时间筛选，计数仅含匹配标注及其完整引用链。未命中返回空列表，仍复核整批来源，不按查询值读取其他回执。

`mode="attribution"` 可附 `relation_at`。经当前授权与来源复核后，仅列出在该时点已经可知且仍有效的待核关系，仅按返回记录计算文件与原始依据数。未标关系的记录不参加筛选。这是对用户声明的时间条件进行核对，不能据此确认历史身份、原文当时可见性或报告资格。修订须另行冻结，既有证据保持原样。

### 当前研究成果复核

归因与成果复用共用来源复核。整批首次读取后，按命中逆序再次读取原文分块、下载原件并核对文档状态，再检查库、账号、发布清单及会话。每批至多 8 个不同命中，同一命中在每轮只查一次。原始依据和转述逐项对应原 `hit_id`、`document_version`、`sha256` 和定位。任一下载撤权（403）、内容或分块变化、文档停用、同内容换版（409）均拒绝整批，不返回部分标注，不改写旧证据。两轮复核仍受原请求超时限制，上游各次读取不构成原子快照。

向 `POST /api/research/knowledge/read` 提交 `mode="reuse"`、当前 `session_id` 和 1–8 个不同的 `evidence_ids`，需明确动作头 `X-Research-User-Action: ?1`。同归因读取一样，逐次复核整批权限与版本。不能传关系时间或命中筛选来隐藏所选材料中的反证。返回范围仅限本次选择，未选资料可能包含相反证据。

`groups` 仅列含结论或经验的对象名，按用户填写的同名文本归组，身份待核，不推断观点间的因果或反驳关系。每组 `items` 保留同名标注和原文、条件、版本、定位及转述链。`candidate_indices` 指向结论与经验，`challenge_indices` 指向反证或反对立场，均从 0 起，允许重叠。候选给出条件缺失提示 `conditions_missing` 和按服务端 `checked_at` 判断的 `review_due`，到期为真，无期限为 null。候选仍待人工复核，不进入跨会话记忆，不授予历史或正式报告资格。

用户主动向同一读取接口提交 `mode="security_candidates"`、非空 `query`（最多 80 字符）和可选 `limit`（1–50，默认 20），仅匹配当前账号已授权的天软 A 股离线目录，不刷新。`matched_count` 在截断前计算，`ambiguous` 表示多条，`candidate` 表示一条，`no_directory_match` 仅表示该目录无匹配。快照无效、过期、撤权或摘要变化返回 `insufficient_evidence`，计数为空且不返回候选和摘要。结果中的 `digest` 仅标识当次目录版本。离线接口未提供的目录时间不作推断。`subject_status` 始终为 `unverified`，不写入标注、不合并企业、不认定历史发行关系。

## Host 批准范围的单轮研究

认证用户可先经原 `POST /api/research/knowledge/scopes` 批准原件、截止期和来源时间证据，再在全新研究会话的首条消息中提交 `Prompt.knowledge_scope_id`，同时携带 `X-Research-User-Action: ?1`。Host 在既有提交回执中原子保存 scope、完整请求摘要及实际提交摘要，并把会话标记为 `knowledge_single_turn`；该持久 grant 由 Host 派生，模型文本或 DataKey 不能创建。已受理的相同请求沿原幂等回执返回，新的追问不能复用此会话授权。

正式范围可以包含最多10个获准知识库，不依赖普通 current 同步所选的单库。它继续使用唯一一组工具协议：`research_search_knowledge(query)` 产生不透明的会话 `hit_id`，`research_read_knowledge(hit_id)` 只读取该句柄；不新增同名的 operation／document／chunk 工具。模型不能指定 scope、库或文档白名单。Host 在内部 DataKey 回调中根据持久会话选择正式分支；原生桥另从实际执行元数据注入 `X-Research-Native-Session`，正式调用要求 caller 与获准根会话一致，不能把子会话折叠为根会话来继承授权。

每次正式检索／读取均核对当前 grant、取消／终态、唯一运行中的原生根会话、首个且尚未结束的 turn，以及原生用户消息的 `requestId`。上游 await 后、发布回执或返回正文前再次复核；撤权、取消、原件／分块漂移或 grant 改变即拒绝。正式命中回执同时绑定 scope、原生请求和提交摘要，不能跨会话、跨请求或使用普通 current 回执；失败不回退到 current 检索。没有单轮 grant 的普通 current、登录、tenant、同步及版本 pin 合同保持。

来源时间批准只保存用户提供的证据，不自动获得历史 PIT 或正式报告资格；正式分支仍返回 `historical_eligible=false`，未知来源时点仍标为 `source_time_unknown`。资料冻结、质量复核与正式定稿继续走各自的原入口。本节描述源码合同，不代表真实原生宿主、模型、上游服务或业务报告验收已完成。

撤回登记再登同一原件，旧登记解析返回 409。发布替换后，有权用户仍可阅读旧命中，旧版归因和复用返回 409。阅读、关系时间筛选、批准来源时间和冻结都不授予历史计算资格。当前研究和报告范围的冻结证据在完整性校验后统一返回 `historical_eligible=false`，旧清单、证据 ID 和原始归属保持不变。历史计算仍需独立满足行情及 PIT 准入条件。

### 团队项目交接（33.1B）

System 在事务前调用 `await KnowledgeTeamItems(service, index).list_team_items(actor_id=..., team_id=..., project_id=...)`。`service` 取当前主体的账号 Host。`index` 是受信任的服务端同步查询，接收同名三个参数。每次查询都按当前成员权限返回 `TeamEvidenceIndex` 对应的字典，包含主体、团队、项目、绑定的 `origin/user_id/workspace_id` 和明确发布的团队证据 `items`。每项使用稳定的团队、项目、对象、版本、作者和当前负责人标识，`visibility=team`、`kind=knowledge_evidence`，`sources` 只含库和文档标识及原件与分块的 SHA-256。索引不得来自请求正文，不得扫描个人空间或携带私人笔记。无索引、格式错误或查询故障返回不可用，授权撤回和身份不符须拒绝，只有已获权且确无事项才返回有效空索引。

Knowledge 按当前绑定核对资料库、文档状态、原件与分块版本，整批读取后再次核对分块、原件下载权限与版本、文档状态、资料库、身份及索引。不可见证据省略，索引变化使本次清单失效。仅向 System 返回 `team_id/project_id/kind/object_id/version/author_id/owner_id`，不返回标题、正文、摘要、路径或凭据。原作者离开、负责人待分配或更换都不改写原证据。清单不授予读取、复用或历史计算权限。System 在逐项确认前重新取清单并校验版本与 revision，负责索引接线、项目清单和责任变更。

## 接口与权限

状态和Doctor中的 `expected_release`／`expected_source_commit` 是本适配要求的目标版本，不是已连接服务的运行版本证明。绑定状态还提供 `credential_cleanup_pending`：为 true 表示旧凭据槽保留待处理，不能把新绑定成功解释为旧凭据已全部清理；不会返回凭据内容。

以下路径均位于现有 Host／认证网关边界；调用方不能选择 RWB owner、数据根或上游 URL。默认 `RESEARCH_WEKNORA_ORIGIN` 为空，状态读取不联网。操作员设置仅接受无凭据、路径、查询和片段的 HTTPS origin，HTTP 限回环／localhost。配置无效或缺少授权时拒绝，不降级空间 Key。

| 方法与路径 | 权限与实际作用 |
| --- | --- |
| `GET /api/research/knowledge` | 本机绑定元数据和同步摘要；不探测上游，配置状态不认证服务或报告。 |
| `POST /api/research/knowledge/login` | 明确用户动作；`email`／`password` 只向固定operator origin的官方 `/api/v1/auth/login` 登录已有账号，随后沿原bind核验身份并保存受保护JWT引用；不保存密码，不注册账号。 |
| `POST /api/research/knowledge/binding` | 明确用户动作；接收 `token` 与正整数字符串 `workspace_id`，用上游原生用户身份验证后保存受保护凭据引用。 |
| `GET /api/research/knowledge/bases` | 显式读取该用户当前可见库，返回 `items`；不做问答或建库。 |
| `GET /api/research/knowledge/sync` | 当前账号的启用状态、固定目录、current／pending／error计数、最后扫描与有界跳过原因；不触发扫描。 |
| `POST /api/research/knowledge/sync/config` | 明确用户动作；`knowledge_base_id`、`enabled` 绑定当前用户可见的自有知识库及固定目录，不接收 root。 |
| `POST /api/research/knowledge/sync/scan` | 明确用户动作；空对象执行一次有界同步，指定 inventory 或 register 与 paths 执行 L0，parse 按版本返回 L1 片段，失败保留错误码与旧 current。 |
| `POST /api/research/knowledge/scopes` | 明确用户动作；确认来源可得时点与时间证据，锁定报告期、截止、原件及完整分块指纹。 |
| `POST /api/research/knowledge/search` | `{session_id, query}` 检索当前同步清单并生成会话命中回执；保留普通检索与已批准 scope 的 Top 8 原文流程，不返回生成答案。 |
| `POST /api/research/knowledge/read` | `{session_id, hit_id}` 读取同会话回执并复核源状态；保留当前授权文档读取及 scope 冻结字节复核。 |
| `POST /api/research/knowledge/freeze` | 明确用户动作；`{session_id, hit_ids}` 冻结当前研究回执，只返回证据 ID、清单摘要、会话和资格状态，或沿旧 scope 冻结所选分块及原件，独立写入证据。 |
| `GET /api/research/knowledge/evidence/{identifier}` | 核对当前身份、库、文档和分块指纹后读取本地清单与摘录，不含标注。 |
| `GET /api/research/knowledge/evidence/{identifier}/original/{sha}` | 仅限该证据包含的原件。逐项复核相同摘要对应的文档下载权及上游、本地字节摘要。 |
| `POST /api/research/internal/data/knowledge-query` | 原 DataKey 回调；仅接受 `{session_id, query}`，Host 依据持久会话选择普通 current 或单轮 grant；正式分支另核对可信原生 caller，不接收模型自选 scope。 |
| `POST /api/research/internal/data/knowledge-read` | 原 DataKey 回调；仅接受 `{session_id, hit_id}`，正式句柄绑定当前 scope／请求／grant；不开放配置、扫描或冻结。 |

两项证据 GET 均禁止缓存。当前研究要求原会话仍允许资料、同步启用且绑定同一服务、用户、空间和库。旧 scope 证据通过原批准范围核对服务与文档。摘录读取权与原件下载权分别核验。相应授权或内容无法复核时拒绝返回，已保存的证据仍保留。DataHub 的 `capture_ref` 不提供知识库原件或下载授权。

资料异步操作在网络读取、授权复核和存储提交全过程持有既有 resident `admission`；维护冻结生效时拒绝新操作，返回 `knowledge_maintenance_busy`，不通过查询通道绕过停机门。绑定元数据写前及读取同为16 KiB上限，超限不写入不可恢复的大记录。

登录绑定、JWT高级绑定、同步配置／手动扫描、scope与freeze要求 `X-Research-User-Action: ?1`，不授予内部工具写权限。JSON请求有明确长度且不超过64KiB，验证失败不回显JWT或密码。浏览器提交即清空密码／JWT输入，密码只在本次登录内存中转发，不写入凭据库、配置、日志、草稿或持久浏览器存储。仅JWT经既有受保护后端保存。登录失败保留旧绑定，切换身份后旧同步配置不能继承或读取；若已有旧身份配置，`reconfiguration_required` 表示须先按明确授权保全并安全处理旧绑定资料，再作全新配置，设置按钮不覆盖旧owner标记或移植历史。失效、撤权及空间变化重新核对，不自动续令牌或回退管理员。

RWB owner 是当前 `Store.root` 的摘要，绑定及证据复制到其他账号根会拒绝。WeKnora 的 `file_hash` 是来源 MD5；范围权威使用实际下载字节的 SHA-256，以及按分块身份、文档／库身份、正文、序号和定位计算的完整指纹。报告查询在上游召回前附加允许文档 ID，前后复核当前身份；原件、分块或库范围漂移均拒绝。原件每件8 MiB、冻结事务32 MiB、manifest256 KiB，单次超限保持失败，不裁剪证明；历史保全流式读取，不因已保存记录超过1000条或总原件超过64 MiB而使正常使用停止。冻结仍要求实时身份和库权限核验成功，原件endpoint故障可使用先前已验证的本地pin，不提供离线授权降级。

`available_at`、`time_evidence` 和 `confirm_source_times=true` 记录认证用户对真实来源证据的明确批准，**不是自动推导的发布时间或历史 PIT 认证**。晚于 cutoff、未知时点和重复文档在上游检索之前拒绝。报告 scope 不能由 DataKey、四项只读 MCP 或模型文本创建。既有正式报告的质量及定稿权威不变。

## 本机诊断与保全

Doctor 的可选 `knowledge_backend` 项只检查当前账号内的绑定、不可变证据及同步保全摘要，不读凭据、不联网、不创建未配置的数据根。已配置不等于已连接，模型与报告验收保持 `NOT_RUN`。`knowledge-backend/` 与 `knowledge-sync/` 加入既有私网账号保全；中断 staging、未知目录、哈希变化或预算超限阻止收尾与切换，不清空或迁移原件来放行。

现有一键安装不安装 WeKnora／Go／Ollama、下载模型或新增 Python／Node 依赖。同步、回执和保全使用既有依赖及标准库 SQLite；macOS Bootstrap 在原步骤校验新增模块可导入，仍须最终候选的干净安装证据。本轮原实例恢复和本机服务配置按当前明确授权操作，实际资料切换与原周报接受另行留证。

## 只读候选工具

`scripts/weknora_candidate.py` 仅使用标准库，不调用网络、Docker、模型或凭据，不扫描生产资料、不创建／复制／删除文件。CLI 只读指定 JSON，返回有界摘要与哈希，详细条目可由 Python 函数取得。错误仅输出稳定错误码，不回显原文、路径或秘密；日志由宿主收集到任务 `logs/`。

```bash
python scripts/weknora_candidate.py capacity /explicit/capacity.json \
  --available-disk-bytes 0 --available-memory-bytes 0
python scripts/weknora_candidate.py inventory /explicit/materials.json --root /explicit/material-root
python scripts/weknora_candidate.py benchmark /explicit/gold.json /explicit/actual.json
```

以上是参数示例，`0` 不是容量准入。退出码 `0` 表示本项输入检查通过，`1` 表示容量或基准未达标，`2` 表示输入拒绝。任何结果都不授予安装、启用、迁移或部署权限。

### 容量清单

清单 `schema_version=1`，固定 `release` 和 `source_revision`。`components` 恰好包括 `app`、`frontend`、`docreader`、`paradedb`、`redis`；每项声明 `image`（`repository@sha256:<64hex>`）、`platform=linux/arm64`、正数 `image_bytes` 和 `peak_memory_bytes`。`proof` 绑定 `image_digest`、`platform`、`source_revision` 和 `evidence_sha256`；前三个产品组件源码必须等于固定版本，第三方组件记录自己的源码版本。

`disk_bytes` 必须包含正数 `originals`、`database`、`index`、`parsing`、`recovery`、`reserve`。恢复副本估算不得小于原件、数据库及索引之和。总磁盘峰值为五组件镜像加上述各项；总内存峰值为五组件峰值加 `memory_bytes.parsing_extra` 及正数 `memory_bytes.reserve`。可用容量由调用方提供本次实测值，不以 Docker 总分配内存冒充空闲内存。

工具核验声明之间一致性，**不验证镜像仓库或证明文件真实性**；回执保留 `artifact_evidence=declared_not_runtime_verified` 和 `deployment_authorized=false`。镜像 digest／源码／ARM64 的实际构建证明与现场容量准入仍需单独完成，不填造示例 digest 作为真实证据。

### 显式资料盘点

旧底座分为会话inputs/outputs、网页取证、DataHub快照及Dossiers/固定Workflow资源四层，并非单一原件仓库。Store的附件ID来自相对路径摘要，不是原件内容哈希；网页取证和DataHub另有内容哈希合同。盘点必须区分这些身份，保留旧引用解析；模板、底稿、输出与金融快照继续由RWB管理。现场有界引用审计仅观察当前文件哈希，不能补造缺失的历史哈希；真人及WeKnora用户/空间未映射的资料保持原状。

清单 `schema_version=1`、`owner_id` 明确，`materials` 每项包含同一 `owner_id`、唯一 `source_id`、`kind=research_material`、根内规范 `relative_path`、历史 `legacy_ref`；可选 `original_sha256` 用于复核已知原件。函数 `inventory(root, manifest)` 只打开列出的文件，输出原件 SHA-256、大小、逻辑身份和旧引用，不保存正文或复制资料。

未知／其他归属、金融快照、模板、工作底稿、正式报告，以及 `snapshots/templates/workbooks/outputs` 路径拒绝纳入。符号链接、硬链接、根外／遍历路径、非普通文件、读取期间变化和超过容量上限均拒绝。单件上限 128 MiB、每清单上限 512 MiB／200件；超限须分批，不放宽门槛。盘点通过不表示已迁移，旧引用和原件继续保留。

### 冻结检索对照

先准备并冻结 `gold`：恰好20条唯一 `question_id` 与非空 `expected_document_ids`；`documents` 登记受准入文档的 `document_id`、`original_sha256` 和可核验引用对 `locator/excerpt_sha256`。完成金标后再采集实际检索，不能从新输出反填金标。

`actual.gold_sha256` 必须等于完整 gold 的规范 JSON SHA-256；实际20条问题逐一对应，每题至多8个顺序命中，每个命中包含文档身份、原件哈希、定位和引文哈希。至少18／20题命中预期来源，所有返回引用均与冻结语料匹配，且无语料范围外命中，才返回 `passed`。完整逐题预期／实际记录及其哈希由函数返回，CLI 只输出摘要。

此检查只计算**提供的冻结材料**是否达标，保留 `live_acceptance=false`。真实金标质量、实际检索调用、时点和权限由 RWB 及操作员独立验证；合成测试通过不能冒充实际周报检索或业务验收。

## 实施与验收状态

按顺序进行：显式盘点 → 候选容量及版本核验 → 隔离资料管理／检索 → 截至2026-10-30华安ETF周报固定资料对照 → 原窗口明确交接 → 同一 Workflow 的 Word／Excel 集成 → 按资料库分批切换。原窗口继续生产，不平行生成另一份周报。

只读候选工具不能证明本轮原实例恢复、新目录已完成同步、真实 Embedding、命中质量或原报告材料接受。恢复／备份、实际链路、双用户及撤权、原生宿主、完整报告、最终候选 CI、常驻服务与其他平台各自取证，缺项保持 `NOT_RUN`／`BLOCKED`。本轮原数据保留且不凭源码迁移；旧付费记录缺口继续单列，不能用新零生成观测覆盖历史未知。

非秘密origin的stdlib校验由 `research_workbench_entrypoint/knowledge_configuration.py` 供公开dispatcher和冷Doctor共用，冷诊断不导入server启动模块或访问凭据。该修复与资料网络／存储admission仍使用原账号及维护边界，没有新增服务或执行角色。

## FinGPT 完整应用接管

首批通过原多用户网关的固定原生 OIDC/userinfo 登录桥，将 FinGPT 接到完整 WeKnora 工作台。用户只登录 RWB，继续使用原绑定的 WeKnora 身份；Claw 本批不替换。Cookie 代理边界、原 MCP 独立授权以及不备份的旧聊天删除顺序见[完整工作台合同](research-web-fingpt-workspace.md)。源码、隔离真实浏览器、必要 CI 和生产部署分别报告，不以配置启用声明所有模型和金融质量通过。

## 报告引用的实时核验（R34）

<!-- architecture-review {"group":"knowledge-backend","structure":"unchanged","reason":"在 knowledge_backend 内新增只读报告引用核验器 report_citations.py，复用现有 KnowledgeService 授权、冻结清单与双轮字节/分块校验，未新增路由、存储或外部依赖。","diagrams":[]} -->

`app.research_web.knowledge_backend.report_citations` 提供 `knowledge_source_id` 与 `KnowledgeCitationChecker`，供报告宿主按当前认证主体逐请求复核冻结清单与精确摘录定位（`source_kind="knowledge_evidence"`、129 字符 `evidence_id:excerpt_sha256`）。同时覆盖批准范围与当前研究两条通道，在读取前后校验身份、库权限、发布版本、两轮原件与分块指纹，撤权、缺件或换版均 fail-closed 拒绝；接入边界见 [报告引用的 Knowledge 实时核验](knowledge-report-citations.md)，离线回归见 `tests/research_web/test_weknora_report_citations.py`。
