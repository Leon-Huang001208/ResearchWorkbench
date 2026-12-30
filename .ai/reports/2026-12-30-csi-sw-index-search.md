# 2026-12-30 全站搜索与资产页补齐中证全收益（`.CSI`）与申万一级行业（`.SI`）指数

- 宿主平台：macOS（Mac mini），任务类型：功能修复
- 本平台验收范围：macOS 本地构建、UI Token 门禁、文档与项目约束检查、JS/Python 自动化回归及适用 GitHub CI（`check` / `checks`）；Windows / Linux 原生及对应平台 CI 保持 `NOT_RUN`。

## 变更摘要

1. **底部全局快捷搜索与资产页（`app/research_web/ui/asset-datahub.mjs`）**
   - 在 `MULTI_ASSET_CATALOG` 补充 9 只已同步至 WorkDisk 的核心中证官方全收益/宽基指数（`H00922.CSI`、`000922.CSI`、`H00300.CSI`、`H00905.CSI`、`H00852.CSI`、`H00016.CSI`、`H30269.CSI`、`000510.CSI`、`932000.CSI`）与 31 只申万一级行业指数（`801010.SI`–`801980.SI`）。
   - 扩展 `searchMultiAssetCatalog`、`normalizeAssetSymbol`、`detectAssetType` 与 `isSupportedAssetSymbol` 识别 `.CSI`/`.SI` 及其直达代码（如 `H00922`、`801010`），并在资产页 `loadIndex` 中跳过对 `.CSI`/`.SI` 无效的 `core-v1` 快照请求，直接通过 `get_index_kline`（本地 WorkDisk 零网络读穿）填充 K 线走势与点位头。
2. **FinGPT `@` 提及与 Compare Studio（`mentions.py`、`compare_prefetch.py`、`AssetSearchBox.tsx`、`asset-candidates.ts`）**
   - 同步收录上述 40 只指数并支持任意合法 `.CSI`/`.SI` 代码直达合成、类型识别、候选去后缀精排与 Compare 预取识别。

## 独立评审记录

### FinGPT / Mentions / Compare 独立评审（`alphadesk-qa`）
- 仅扩展多资产静态目录项与直达代码正则，复用了既有 DataHub 指数契约与 WorkDisk 读穿链路，不改动 API 路由、鉴权或存储结构。

### Web UI / Search 独立评审（`ui`）
- 仅在 `asset-datahub.mjs`、`AssetSearchBox.tsx`、`asset-candidates.ts` 内扩展目录与 symbol 规则，未改动任何视觉样式、布局或 CSS Token（`check_ui_tokens.mjs` 保持 PASS）。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 fingpt_harness/mentions.py 与 compare_prefetch.py 内扩充中证 .CSI 与申万 .SI 指数目录及代码识别正则，不改动 HTTP 路由、鉴权或持久化结构。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 ui/asset-datahub.mjs 与 ui_frontend/src/{AssetSearchBox.tsx,asset-candidates.ts} 内扩充指数目录、归一化与直达搜索匹配，不改动页面结构、视觉样式或状态流。","diagrams":[]} -->
