<a id="要完成什么"></a>
<a id="前置条件"></a>

打开技能快览，确认版本、输入和所依赖的工具，再把选中的版本加入研究草稿。实际执行前，工作区还需要可用的模型和该技能所需的资料与权限。

<a id="使用路径"></a>
<a id="预期结果"></a>

## 从能力中心添加技能

1. 打开「能力中心 → 技能 → 全部技能」，按分类查找，并将状态筛为「当前可用」。
2. 打开快览，核对版本、所需资料和工具，点击「立即使用」。
3. 确认该技能已加入研究草稿，再补上对象、时间范围、材料和交付要求。准备好以后发送任务。
4. 任务结束后，检查实际使用的技能、来源和交付结果。技能可能交付聊天回答或文件，取决于所用版本和当前可用的工具。

研究港美股时，先核对技能要求的市场、币种和复权方式。查找阿里巴巴可用 `market=ALL`，选择港股 `09988.HK` 或美股 `BABA.US` 后，分别核对交易日和计价币种。港美股收盘快照可能延迟，历史日线仅支持不复权。如果技能要求前复权，缺少符合条件的数据时应停止计算。

查找指数时传 `asset_type=index`，核对指数代码、成分生效日和数据授权。板块成员或 ETF 前十大持仓不能替代指数成分和权重。工具支持的市场与参数见[数据工具参考](../../../outputs/research-web-architecture/reference-datahub-tools.html)。

假设你有一份年报，可把下面这段任务放入草稿，再附上报告。

> 根据我提供的年报，说明公司资本配置的三项主要变化。每项注明年份和原文出处，单独列出年报里无法确认的判断。

<a id="常见错误"></a>

## 找不到技能或技能无法执行

- 「当前可用」中找不到技能时，去掉状态筛选，打开快览查看依赖和适用场景。部分技能需要从对应场景入口使用。
- 遇到依赖不足时，确认所需资料、数据来源或模型工具。接口返回 `draft`、`invalid`、`blocked_dependencies` 或 `disabled` 时，先按对应状态处理。见[Skills（研究技能）](../../../outputs/research-web-architecture/reference-skills.html#状态与版本)。
- 需要修改内置技能时，从能力中心复制它，编辑和发布自己的版本。
- 预期的文件没有出现时，核对版本声明的输出格式和当前可用的工具，再查看实际交付记录。

<a id="最小可运行示例"></a>

## 用 HTTP API 查目录和详情

登录后可在 Research Web 主界面的开发者工具 Console 中读取目录。详情请求使用目录实际返回的 `id`。

```javascript
const response = await fetch("/api/research/capabilities?kind=skill");
if (!response.ok) throw new Error("HTTP " + response.status);
const result = await response.json();
console.table(result.items.map(item => ({
  id: item.id, name: item.name, category: item.category,
  status: item.status, readiness: item.readiness?.status
})));
```

选一项返回的 id 查看详情，不要自行编造技能标识：

```javascript
const selected = result.items.find(item =>
  item.category === "投资大师 · 国外" && item.readiness?.admitted === true
);
if (!selected) throw new Error("当前没有就绪的国外投资大师技能，请先查看模型工具配置");
const detailResponse = await fetch(
  "/api/research/capabilities/" + encodeURIComponent(selected.id)
);
if (!detailResponse.ok) throw new Error("HTTP " + detailResponse.status);
const detail = await detailResponse.json();
console.log(detail);
```

## 相关参考

- [Skills（研究技能）](../../../outputs/research-web-architecture/reference-skills.html)
- [HTTP API · 能力中心](../../../outputs/research-web-architecture/reference-api-capabilities.html)
- [确认当前账号能用哪些数据](../../../outputs/research-web-architecture/guide-data.html)
