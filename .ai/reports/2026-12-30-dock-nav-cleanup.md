# 左侧栏移除重复设置与账号图标复核

移除 `PrimaryRail.tsx` 左侧图标栏底部的「设置」和「账号」两个图标，统一沿用顶部右侧齿轮与账号入口，左栏仅保留业务模块。设置或账号浮层打开时，左栏依据 `rwb.last_non_settings_hash` 保持原业务模块高亮，关闭后回到原业务页。

本记录依据 `PrimaryRail.tsx`、`scripts/check_ui_route_integrity.mjs` 与导航测试改动。详细说明见 `docs/research-web-ui.md`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅移除左侧图标栏中与顶栏重复的设置和账号入口，路由、权限校验、浮层承载与既有接口边界均未变化。","diagrams":[]} -->
