# 多用户绑定邮箱登录与反向代理子路径挂载（`X-Forwarded-Prefix`）交付报告（2026-12-11）

- **范围**：
  1. **多用户绑定邮箱双登录（`accounts.py`、`gateway.py`、`server-accounts.html`）**：
     - `AccountStore` 在 `accounts` 表新增可选、唯一、小写归一的 `email` 字段，并在初始化阶段对存量 `accounts.sqlite3` 执行幂等迁移（`ALTER TABLE` + 部分唯一索引 `WHERE email IS NOT NULL`）；未绑定邮箱时 `Account.public()` 键集合与旧版完全一致。
     - `AccountStore.login` 同时接受 `username` 或绑定 `email` 登录同一账号，并在同一账号的用户名与邮箱桶间共享登录失败限流计数；`reset_password` / `change_password` 同步清理双桶计数；`Login.username` 长度上限放宽至 254，`POST /api/server/users` 支持可选 `email` 字段。
  2. **反向代理子路径前缀支持（`X-Forwarded-Prefix`）**：
     - `gateway.py` 对 `X-Forwarded-Prefix` 做严格小写 ASCII 路径段白名单校验（仅允许 `(?:/[a-z0-9][a-z0-9_-]{0,31}){1,4}`，非法输入自动降级回根路径 `/`），按前缀自动作用域化 `rwb_session` / `rwb_documentation` Cookie 路径（`<prefix>/`）、改写 `/auth` 与 `/` 重定向，并向 HTML 注入符合严格 CSP `script-src 'self'` 的 `<meta name="rwb-base-path" content="...">` 与静态资源前缀。
     - 前端 `ui/server/*`、`ui/app.mjs`、`ui/appearance.css` 与 `SettingsWorkbench.tsx` 统一读取 `rwb-base-path` 改写 `fetch`、`EventSource`、`XMLHttpRequest`、`window.open`、DOM 根路径资源与登出跳转；未携带 `X-Forwarded-Prefix` 时根路径 `/` 行为零变化。
- **架构影响核查**：未新增进程、未新增依赖、未新增公开 HTTP 路由，不改变桌面端或既有 Tailscale 私网根路径边界。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Propagated validated rwb-base-path meta prefix across login/session/account UI modules, appearance.css relative mask URL, app.mjs shell-dist loader, and SettingsWorkbench logout redirects without changing routes, dependencies, or token budgets.","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Added optional unique email column with idempotent SQLite migration and shared rate-limit login lookup in AccountStore plus strictly validated X-Forwarded-Prefix cookie/redirect/HTML prefixing in gateway.py without adding processes, routes, or weakening origin/CSRF boundaries.","diagrams":[]} -->
