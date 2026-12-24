# 正式版专题页子路径前缀 404 修复

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有专题看板、主线图谱与旧版框架桥接中按安全正则拼接 globalThis.__RWB_BASE_PATH__ 前缀，不修改 app.mjs，未新增路由、服务、持久化或视觉样式变更。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅在既有网关 proxy 函数中对带已校验 X-Forwarded-Prefix 的 /frameworks-embed/ 200 文本响应补齐子路径前缀，无前缀时保持原样流式透传，不新增路由、存储或外部依赖。","diagrams":[]} -->

Product-Progress: not-required — 聚焦修复反向代理子路径前缀下专题页 404 缺陷，不新增产品模块或能力边界。

- **根因**：反向代理以子路径（如 `/rwb`）挂载正式版时，前端专题页硬编码 `/frameworks-embed/...` 且 6 个预编译专题产物内部硬编码了 `/frameworks-embed/<slug>/...`，导致请求丢失子路径前缀返回 404。
- **修复**：前端 4 处统一拼接校验后的 `__RWB_BASE_PATH__`，网关层在 `X-Forwarded-Prefix` 非空时对 `/frameworks-embed/` 文本响应重写前缀，完整保留预编译静态资产 SHA-256 契约。
