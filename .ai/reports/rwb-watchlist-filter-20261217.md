# 自选成员筛选验收

macOS 开发预览 18088。自选主表在去重后按名称和代码匹配，再按当前列排序。筛选时禁用拖动，切换分组清空。最近浏览在行情缺少简称时保留原名称。

首次仅运行 3 项静态测试，因缺少构建产物跳过运行时用例。构建并重启预览后，发现组合输入时 Esc 清空内容、行情代码覆盖最近浏览简称。修复后在 828787ba 对应源码上执行以下检查。

- `RWB_REQUIRE_SHELL_DIST=1 node --test tests/javascript/research_web_market_asset_polish.test.mjs tests/javascript/research_web_watchlist_*.test.mjs tests/javascript/research_web_asset_overseas_charts.test.mjs` 共 49 项通过，无跳过。
- 页面和运行时健康检查均返回 200。最近浏览 11 项，查阿里巴巴显示 09988.HK、BABA.US 和 89988.HK。全角小写美股代码、港股前导零、腾讯简称各命中 1 项。原自选 5 项，筛选全角 600519.sh 后为 1/5，无匹配为 0/5。合成组合输入期间 Esc 保留内容，普通 Esc 清空。切回自选后 5 项顺序保持。
- 首次项目约束提示缺少模块说明、首页复核与结构评审。未验证物理输入法和跨账号实机切换。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"自选列表在现有资产组件内对当前账户的可见成员进行本地筛选，继续复用行情映射和分组事件，不增加接口、服务或持久化状态。","diagrams":[]} -->

## 预览联动返修

独立复审指出筛选后高亮与日线请求分离。在 `6dddff09` 的构建产物上新增断言，筛选阿里巴巴后高亮为 `09988.HK`，请求仍为 `600519.SH`。表格高亮与预览请求现共用筛选、排序后的选中项。另以可控响应复现未完成请求切到缓存股再返回后仍显示 `600000.SH` 的问题。复用请求时恢复目标代码并清除旧图线，保留原响应归属检查。

- `RWB_REQUIRE_SHELL_DIST=1 node --test tests/javascript/research_web_market_asset_polish.test.mjs tests/javascript/research_web_watchlist_*.test.mjs tests/javascript/research_web_asset_overseas_charts.test.mjs tests/javascript/research_web_asset_datahub.test.mjs` 共 75 项通过，无跳过。
- 重新构建并挂载 18088，页面和运行时均返回 200。最近浏览中只输入筛选词，未点击证券行。`09988.HK`、`BABA.US`、`600519.SH`、`09988.HK` 四次高亮与预览代码一致，均绘制日线 SVG。无匹配时无高亮、无图、无加载骨架，返回原自选仍为 5 项。缓存竞态由自动化用例控制响应顺序。
