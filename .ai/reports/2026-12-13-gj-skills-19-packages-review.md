# 国金 `skills-20261120.zip` 全量 19 分包逐项质量评审与改造方案报告（V2-3.2）

- **评审日期**：2026-12-13
- **归属轨道**：Wave 1 窗口 2 · Track C Phase C1（`V2-3.2`）
- **输入归档（只读）**：`/Users/leon/.t3/userdata/attachments/6b939913-f430-4651-a4ef-7d55beab1c70-192fbba0-252e-414e-a393-8739140dbd60-zip.zip`（12.86 MB，内含 `skills-20261120/` 下全部 19 个子 zip 分包）
- **前置基线**：[.ai/reports/2026-12-03-gjresearch-phase1-4.md](2026-12-03-gjresearch-phase1-4.md)（已覆盖前 12 个分包的基础评估/骨架移植；本报告补齐剩余 7 个未评包并完成全部 **19/19 逐项定级与改造闭环**）

## 一、评审总览与处置分布（19 / 19 全覆盖）

| 处置结论 | 数量 | 涵盖分包 | 核心原则 |
| :--- | :---: | :--- | :--- |
| **保留改造（深度重构/升级）** | **9** | `llm-wiki`、`kb-classify`、`mineru-pdf-extractor`、`tencent-meeting-minutes`、`financial-dashboard`、`financial-model-updater`、`gj-framedistill`、`海外数据skills`、`科技数据skills` | 去外部云端黑盒/Windows 强绑定/明文配置，全面改接自有统一仓、本地零 Token 工具链与 `research-wiki` |
| **吸收重写（仅取方法/字段/规则）** | **7** | `auto-quant`、`announcement-filter`、`lhb-data`、`wkf-panel-skill`、`overseas-investment-masters`、`active-quant`、`excalidraw-skill` | 摒弃私有 MySQL/直连第三方爬数，将其算法模型、审计规则、可视化交互范式重写到 RWB 原生模块 |
| **废弃（禁搬爬虫，仅提炼只读字段规范）** | **3** | `alphapai-crawler`、`seekingalpha`、`jinmen-finance-render-md` | 存在登录态/Playwright 爬虫、未授权网站私有 API 抓取或受版权/权限门控回放抓取风险；绝不照搬爬虫代码，仅提炼投研卡片与纪要字段结构 |

---

## 二、19 个分包逐项技术审计矩阵

| # | 分包名 | 文件数 / 解压体积 | 原外部主机与第三方依赖 | 前序状态 | 本次处置结论 | 质量 / 合规 / PIT 评审与 RWB 落地点 |
| :---: | :--- | :---: | :--- | :--- | :--- | :--- |
| 1 | `llm-wiki.zip` | 14 / 58 KB | 无外部主机，纯标准库 | Phase 3 已落 V1 骨架 | **保留改造**（C1 已升级 V2） | 原包为 `inbox/raw/wiki` 静态三层，缺防雪崩、Era 演变链与毫秒索引。**本次 Phase C1 已升级为 `app/research_web/llm_wiki/` V2 图谱内核**（2 层浅目录 + 稳定 `node_id` + YAML 多维分类 + 双区 Era/自动 Snapshot + 1-Hop + 周度单向 DAG + `wiki_index.sqlite`）。 |
| 2 | `kb-classify.zip` | 16 / 49 KB | 无外部主机，`config.txt` | Phase 4 已落基础版 | **保留改造**（C1 已升级 V2） | 原包仅含 8 行业关键词分类。**本次 Phase C1 已升级 `app/research_web/research_skills/kb_classify.py`**，扩展覆盖全部 31 个申万一级行业、主题标签与严格 1-Hop 叶子页路由器 `route_atom_to_leaf_nodes`。 |
| 3 | `mineru-pdf-extractor.zip` | 3 / 23 KB | `mineru.net/api/v4`、`requests`、`config.json`（含 `MINERU_TOKEN`） | **未评（本次新增）** | **保留改造**（C1 已重写） | **高风险缺陷**：原包把本地投研/公告 PDF 直接上传至外部云端 `mineru.net`，且要求明文 `MINERU_TOKEN` 并轮询 5 分钟，既泄露私有文件又拖慢批处理。**本次 Phase C1 已重写为 `app/research_web/research_skills/mineru_pdf_intake.py`**：零云端黑盒，本地 `pypdfium2 + pdfplumber` 秒级提取干净 Markdown + CSV 表格 + PNG 图表切图，并保留纯本地 `/Users/leon/.local/bin/mineru` CLI 可选适配，直接写入 `00-intake/sources/`。 |
| 4 | `tencent-meeting-minutes.zip` | 4 / 26 KB | 无外网，硬编码 `E:\TMSpeech.exe`、`WeMeetApp.exe`、`os.startfile`、`psutil` | **未评（本次新增）** | **保留改造**（C1 已重写） | **平台缺陷**：强绑定 Windows 桌面进程监控与作者个人盘符 `C:\Users\tjgao\`，macOS/Linux 完全无法运行。但其「完整保留原文不删减 + 结构化表头 + 精修」方法论极具价值。**本次 Phase C1 已重写为跨平台 `app/research_web/research_skills/meeting_minutes_intake.py`**，兼容 TMSpeech 日志/原始 MD/JSON/纯文本转录，提取发言人、Q&A 与待办，强制标定 `source_tier: meeting_note`（禁引作财务定数）接入 `00-intake/`。 |
| 5 | `active-quant.zip` | 7 / 96 KB | 私有 MySQL (`activequant` RDS 白名单)、`pymysql`、`config.json` | **未评（本次新增）** | **吸收重写**（Phase C2/D） | 原包本质是「行业/个股主观投资框架问答 + 单文件 HTML 看板 + 逐月基本面记忆时间线」，核心价值在于 **「有效逻辑单链 + 逐月记忆演变 + 产业链供需环节问答」** 的交互与数据视图设计；但底层强绑定第三方私有 RDS 无法复用。建议在 Phase C2/D 吸收其「逻辑单链 + 逐月记忆时间线」模型，底层 100% 改为查询 `research-wiki`（Era 演变链）与 Track A 统一本地仓。 |
| 6 | `jinmen-finance-render-md.zip` | 8 / 69 KB | `www/mobile/server.comein.cn`、OpenCLI Browser Bridge、Windows 路径 `ffmpeg.exe`、`requests` | **未评（本次新增）** | **废弃**（仅提炼字段） | **合规与平台风险**：通过浏览器会话复用探测进门财经认证 API 并下载受权限门控的音视频/PPT 附件，还硬编码 `C:\Users\will\` 下的 Windows `ffmpeg.exe`。**严禁照搬爬虫与播放页抓取脚本**；仅吸收其路演卡片元字段（`replay_title`、`speaker`、`institution`、`published`、`deck_title`、`transcript_srt`）与 Obsidian 笔记排版结构，统一改由 `meeting_minutes_intake.py` 处理用户合法导出文件。 |
| 7 | `excalidraw-skill.zip` | 3 / 35 KB | `kroki.io`、`libraries.excalidraw.com`、`raw.githubusercontent.com`、`curl` | **未评（本次新增）** | **吸收重写**（按需复用规范） | 开源社区图表生成技能（Apache/MIT 风格 `.excalidraw` JSON 规范 + 社区图标库合并）。风险点在于默认通过外部 `kroki.io` API 导出 SVG（可能外发内部逻辑图文本）。评估结论：**不引入外部 Kroki 上传**，仅保留其 `.excalidraw` JSON schema 参考用于本地白板草图，正式研报/架构图优先沿用本地静态 HTML/Mermaid/ECharts（`finboard` 与 `archify`）。 |
| 8 | `alphapai-crawler.zip` | 29 / 170 KB | `alphapai-web.rabyte.cn`、`cloudfront-s3.rabyte.cn`、`mp.weixin.qq.com`、`playwright` | **未评（本次新增）** | **废弃**（仅提炼字段） | **高合规风险**：依赖 Playwright 复用 Alpha派登录 Cookie 抓取全站研报/纪要/公众号/蓝宝书并持久化 `storage_state.json`。**坚决废弃全部爬虫脚本，绝不迁移**；仅提炼其输出元数据规范（`content_status: full_text | summary_or_metadata`、`body_chars` 及 7 类投研卡片目录结构）用于 `00-intake/` 质量标注与 Phase C2 报告模板设计。 |
| 9 | `seekingalpha.zip` | 2 / 17 KB | `seekingalpha.com/api/v3/*`、`requests`（伪造 Chrome UA） | **未评（本次新增）** | **废弃**（仅提炼字段） | **高合规/反爬风险**：直接请求 SeekingAlpha 非公开 `/api/v3/` 端点并伪造浏览器 User-Agent，易触发 Cloudflare/反爬封禁且违反条款。**坚决废弃爬虫脚本**；仅保留其规范字段结构（`title`、`author`、`publish_time`、`summary`、`themes`），海外公司研究改走 RWB 既有合规公开源（SEC EDGAR / DataHub 公开财经源）。 |
| 10 | `auto-quant.zip` | 177 / 904 KB | `arxiv.org`、`api.semanticscholar.org`、`api.crossref.org`、`gj_db`、`secrets/gjdata.txt` | Phase 4 已吸收 R1-R10 | **吸收重写**（Track D 深化） | 极高工程价值：其 **R1–R10 独立上下文合规审计与单次 OOS 样本外释放门禁** 已落地 `app/research_web/quant_audit/`；`reference/paper` 学术论文检索思路可用于 Track D 金工复现流水线。但其 `gj_db` 数据面板与私有密钥体系已由 Track A 选项 A 统一仓取代。 |
| 11 | `financial-dashboard.zip` | 339 / 12,126 KB | `127.0.0.1:8766`、`api.stlouisfed.org`、`api.fontshare.com` | Phase 3 已落 `finboard` | **保留改造**（Phase C2 接统一仓） | 12 模板 + 视觉/文风双门禁已落地 `app/research_web/finboard/`。后续在 Phase C2（`V2-3.6`）去除外部字体外链依赖，对接 Track A 统一本地仓与研报 `chart_spec.json`，反哺升级 RWB `frameworks/` 逻辑模块。 |
| 12 | `financial-model-updater.zip` | 56 / 334 KB | 无外网，`openpyxl`、`xlrd`、`libreoffice_recalc` | Phase 3 已落 `model_updater` | **保留改造**（Phase C2 建模板库） | GBK 文件名修复、公式防覆盖保护、Wind 公式检测已落地 `app/research_web/model_updater/` 并桥接 `ExcelRelayClient`。Phase C2（`V2-3.7`）在此基础上沉淀三表预测与行业供需标准 Excel 底稿模板库。 |
| 13 | `gj-framedistill.zip` | 228 / 5,477 KB | `www.cninfo.com.cn`、`static.cninfo.com.cn`、`bs4` | Phase 4 已落 `framework_evolution` | **保留改造**（Phase C2 接 V2 Wiki） | 13 套研究框架、版本演化（patch/minor/major）与 Wiki 蒸馏已落地 `app/research_web/framework_evolution/`。Phase C2 将 `distill_framework_from_wiki` 同步支持 V2 浅目录 `node_id` 与 Era 活逻辑区，剥离旧 cninfo 抓取脚本。 |
| 14 | `announcement-filter.zip` | 2 / 10 KB | `akshare`、`pandas` | Phase 4 已重写 | **吸收重写**（Phase C2 接统一仓） | 已在 `app/research_web/research_skills/announcements_lhb.py` 中去 AKShare 耦合重写为消费 DataHub 行数据的 `filter_important_announcements`；Phase C2 接入统一仓 `doc_metadata_index` / `event_timeline_pit`。 |
| 15 | `lhb-data.zip` | 2 / 22 KB | `data.eastmoney.com`、`datacenter-web.eastmoney.com`、`requests` | Phase 4 已重写 | **吸收重写**（Phase C2 接统一仓） | 已重写为 `analyze_lhb_rows`（不直连东财爬虫）；Phase C2 直接消费 Track A 统一仓既有 204,135 行 PIT 龙虎榜数据。 |
| 16 | `wkf-panel-skill.zip` | 12 / 142 KB | `pymysql`、`plotly`、`panel`、`wkf_engine` | Phase 4 已重写 | **吸收重写**（Phase C2 接统一仓） | 威科夫 SPRING/SOS/UTAD 结构识别核心算法已剥离 `pymysql` 重写为 `app/research_web/research_skills/wyckoff.py`；Phase C2 接统一仓动态复权日线与 F9 共振层。 |
| 17 | `overseas-investment-masters.zip` | 7 / 156 KB | `pymysql`、`config.json` | Phase 4 已重写 | **吸收重写**（Phase C2 接统一仓） | 10 大海外大师评分模型已去 `pymysql` 重写为 `app/research_web/research_skills/investment_masters.py`，并与仓库内 33 位大师实证体系对齐；Phase C2 改读统一仓 PIT 财报指标。 |
| 18 | `海外数据skills.zip` | 164 / 6,585 KB | `api.eia.gov`、`api.imf.org`、`api.stlouisfed.org`、`agsi.gie.eu` 等官方公开 API | Phase 2 已接入部分 | **保留改造**（Track A/C2 持续入湖） | 含 `global-commodity-data`（EIA/JODI/OPEC/USDA/IMF/GIE 官方公开商品基本面）与 `global-market-data`，数据源高度正规（官方统计为主）。需严格遵守密钥走 RWB OS 凭据库、绝不写明文 `config.txt`，并在 Track A `V2-1.4` 统一按 PIT 滞后日偏移入湖。 |
| 19 | `科技数据skills.zip` | 53 / 431 KB | `data.sec.gov`、`api.stlouisfed.org`、`data.gov.tw`、WSTS/SEMI/工信部公开统计 | Phase 2 已接入 `industry_alt_data` | **保留改造**（Track A/C2 持续入湖） | 含 `tech-industry-data`（L0–L5 产业链分层 + 指标角色/周期位置/A-B 质量分层元标签），工程口径克制透明（明确声明覆盖边界、量价分离）。建议完整保留其「A 级连续官方序列 vs B 级单期新闻稿不拼接」数据治理规则，纳入 Track A `industry_alt_series_pit` 与 `research-wiki` 电子/通信页。 |

---

## 三、本次 Phase C1 已完成的核心改造交付

1. **`mineru-pdf-extractor` → `app/research_web/research_skills/mineru_pdf_intake.py`**
   - 彻底移除 `mineru.net` 云端 API 上传与明文 `MINERU_TOKEN` 依赖。
   - 实现本地 L0 零 Token 解析链（`pypdfium2` 文本提取 + 扫描件识别 + `pdfplumber` 结构化 CSV 表格提取 + 嵌入式光栅/矢量图表 PNG 切图 + 可选本地 `/Users/leon/.local/bin/mineru` CLI 适配器）。
   - 对接 `00-intake/sources/` 生成含 SHA-256 去重指纹、`atom_id`、申万一级分类、价值分级（`P0`–`P3`）的轻量溯源卡，绝不重复拷贝原始 PDF。
2. **`tencent-meeting-minutes` → `app/research_web/research_skills/meeting_minutes_intake.py`**
   - 彻底移除 `WeMeetApp.exe` / `TMSpeech.exe` / `os.startfile` / `psutil` 等 Windows 独占耦合。
   - 实现跨平台会议纪要解析器，支持 TMSpeech 时间戳日志、原始 Markdown 纪要、JSON 纪要与纯文本 Q&A，保留完整原文不删减，自动抽取发言人、Q&A 问答对、跟踪待办、证券代码与申万行业。
   - 强制标定 `source_tier: meeting_note`（`allows_exact_numbers: false`），通过 `submit_intake_atom` 与可选 `apply_one_hop_update` 安全接入 `research-wiki`。
3. **`llm-wiki` + `kb-classify` → `research-wiki` V2 防雪崩图谱内核**
   - 落地 2 层浅目录、31 申万一级行业种子页、稳定 `node_id` + YAML 零断链重分类、双区 Era 演变链 + `Regime_Shift` 自动 Snapshot、1-Hop 防循环写入、周度单向 DAG 汇总及 `wiki_index.sqlite` 双轨秒查索引。

Product-Progress: not-required — Track C Phase C1 知识图谱内核与离线 L0 研报转档流水线，暂不修改 Web UI
