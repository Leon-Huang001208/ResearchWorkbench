# 多租户网关纵深安全防护与反爬虫加固交付报告（2026-12-11）

- **范围**：
  1. 新增无外部依赖、内存有界的网关安全模块 `app/research_web/multiuser/security.py` 并集成至 `gateway.py`：
     - 受信任代理真实客户端 IP 解析（`RWB_TRUSTED_PROXY_IPS`，默认仅信 `127.0.0.1,::1`，忽略外部直连伪造 `X-Forwarded-For`）；
     - 登录与 Bearer PAT 防暴力破解：单 IP 15 次/分、同账号连错 5 次锁 5 分钟 / 10 次锁 30 分钟（日志仅记录归一化标识哈希，不记录密码），无效 Bearer PAT 高频失败封禁 IP 10 分钟；
     - 防搜索引擎收录、爬虫与漏洞扫描器：公开 `GET /robots.txt`（`Disallow: /`）、全站默认附加 `X-Robots-Tag: noindex, nofollow, noarchive, nosnippet`、`X-Frame-Options: DENY` 与 `Permissions-Policy`，对常见漏洞探测路径（`/.env`、`/.git`、`/wp-login` 等）和恶意扫描/爬虫 UA 提前拦截并累计 3 次自动封禁 IP 15 分钟，绝不唤醒租户后端；
     - 分级令牌桶限流与内部高频取数审计：静态资源（`/static/`、`/server-static/`）走独立高突发通道（1800/分、突发 400）避免并行 ESM 模块加载触发 429；未登录 IP 120/分、已登录常规 API 600/分（突发 150）、数据密集端点与 `/mcp/harness` 120/分（突发 65）并记录 5 分钟高频取数告警 `security_high_volume_data_access`，本机数据桥接使用独立配额通道（180/分）。
  2. 新增 `tests/research_web/test_gateway_security_shield.py` 并登记到 `scripts/select_ci_pytest_shard.py`（301 项）。
- **架构影响核查**：纯应用网关进程内中间件与无状态辅助对象，未新增进程、数据库表、网络端口或外部依赖。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Added in-process GatewaySecurityShield in app/research_web/multiuser/security.py and GET /robots.txt in gateway.py for rate limiting, brute-force lockout, scanner/crawler blocking, and high-volume data access audit without adding processes, databases, or external dependencies.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered tests/research_web/test_gateway_security_shield.py in FULL_CI_SELECTORS (300 -> 301) and synced shard/quota unit tests without changing workflow topology or CI budgets.","diagrams":[]} -->
