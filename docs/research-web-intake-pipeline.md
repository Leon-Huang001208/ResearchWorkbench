# `research-wiki` 多入口自动摄入管道配置与契约（V2-3.4）

> **实现入口**：`app/research_web/research_skills/intake_pipeline.py`  
> **安全红线**：零原件 PDF 拷贝、严禁明文凭据入库或入日志、绝不挂钩非公开微信客户端进程、严格执行信源分级与 1-Hop 单跳写入。

## 一、三类摄入通道与当前状态

| 通道 | 适配器类 / 入口 | 信源分级 (`source_tier`) | 允许引作精确财务数字 | 当前状态 |
| :--- | :--- | :--- | :---: | :--- |
| **本机热文件夹** | `HotFolderIntakePipeline` / `watch_hot_folder` | PDF→`broker_report`；纪要→`meeting_note`；文本→`news` | 仅 `broker_report` | **READY（可立即单次扫描或受控轮询）** |
| **微信合法导出通道** | `WeChatExportAdapter` | `social` | **否（仅机制与情绪）** | **`MANUAL_REQUIRED`**（需用户指定合法导出 JSON/TXT 目录） |
| **飞书 Bot 只读通道** | `FeishuBotIntakeAdapter` | `meeting_note` / `news` | **否** | **`MANUAL_REQUIRED`**（需用户在本机设置页/系统凭据库配置 AppID 与 Verification Token） |

## 二、标准摄入四步防雪崩闭环

1. **SHA-256 幂等判重**：每个投入热文件夹的文件计算 SHA-256 并登记于 `00-intake/hotfolder-state.json`，避免重复处理。
2. **L0 去噪与原子化拆条**：过滤表情/空句/口水短消息，按类型分发到 `mineru_pdf_intake`（零拷贝溯源卡）、`meeting_minutes_intake`（保留完整原文）或文本/Bot 拆条器，生成带 `atom_id` 的 `AtomicIntelCard`。
3. **严格 1-Hop 单跳扇出写入**：先落 `00-intake/daily-briefs/YYYY-MM-DD.md`，再经 `route_atom_to_leaf_nodes` 路由至最多 2 个叶子节点并调用 `apply_one_hop_update`，同步追加 `00-intake/dispatch-log.md`。
4. **索引刷新**：有新增入库时自动调用 `rebuild_wiki_index` 更新 `wiki_index.sqlite`。

## 三、待用户确认的外部 Bot 配置项（`MANUAL_REQUIRED`）

- **微信导出目录**：本管道不绑定任何非公开微信客户端 Hook；如启用微信素材导入，请将合法导出的 WeFlow/聊天记录 JSON 放入热文件夹即可自动识别为 `wechat_export`。
- **飞书 Bot 凭据**：如需直接接入飞书开放平台事件回调，需在用户明确授权后通过系统凭据库注入 Verification Token（绝不写入代码或仓库配置），并由 `FeishuBotIntakeAdapter.verify_token` 执行常量时间校验。
