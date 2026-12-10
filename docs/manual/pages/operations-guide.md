<a id="安装前确认"></a>

在 macOS 安装 Research Web，打开主界面，再用 Doctor 查看本机运行状态。其他平台和部署方式请先核对安装说明与平台验收记录。

## 使用现有安装器

在 RWB 仓库根目录执行：

```bash
./setup-web.sh --runtime native
```

安装完成后，按安装器输出打开主界面，返回终端执行：

```bash
./rwb web doctor
```

查看 Doctor 给出的检查结果和需要处理的项目。Docker 安装及其他平台入口见[完整安装说明](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/research-web-installation.md)。

## 配置顺序

1. 登录 Research Web，核对当前账号。
2. 需要运行研究任务时，配置所用模型，发起一次小任务检查运行环境。
3. 需要外部数据时，配置所用来源，再[确认当前账号能用哪些数据](../../../outputs/research-web-architecture/guide-data.html)。
4. 需要外部客户端时，按[连接 MCP 客户端并读取已授权资料](../../../outputs/research-web-architecture/guide-mcp.html)完成应用登记与授权。

凭据请通过本机设置或操作系统凭据库录入。配置完成后，可以[用一份资料完成第一次研究](../../../outputs/research-web-architecture/getting-started.html)验证日常工作路径。

## Mac mini 常驻部署与本地行情仓

- **常驻服务不可变发布槽部署**：Mac mini 线上服务支持通过 `rwb resident deploy` 将已通过主线 CI 的提交发布至独立不可变发布槽并完成健康切换与一键回滚，详见[网关与常驻升级说明](https://github.com/Leon-Huang001208/ResearchWorkbench/blob/master/docs/research-web-gateway-upgrade.md)。
- **WorkDisk 本地行情仓运维（可选，默认关闭）**：通过 `rwb local-data init` / `sync` / `status` / `gaps` 在 `/Volumes/WorkDisk/Data/RWB/market-data` 维护本地增量分区仓；设置 `RWB_LOCAL_DATA_READ_ENABLED=1` 后由 `DataHub` 优先读取，口径与门禁见[WorkDisk 本地化行情仓](../../../outputs/research-web-architecture/reference-data.html#workdisk-本地化行情仓local_store与优先读链路)。
- **DataHub 终端命令行（`./rwb data`）**：无需启动 Web 服务，使用 `./rwb data domains --json`、`./rwb data tools --json`、`./rwb data describe <tool_name> --json`、`./rwb data run <tool_name> --json` 与 `./rwb data catalog --json` 直接检查本地数据源就绪态并调用与 HTTP/MCP/内部 DSH Agent 一致的 52 个业务工具（用法见[CLI 调用入口](../../../outputs/research-web-architecture/reference-datahub-tools.html#cli-调用入口rwb-data)）。

<a id="相关内容"></a>

## 日常检查

用 Doctor 检查安装与运行环境，用来源详情确认配置和权限，再用具体任务的状态核对本次查询或交付。有异常时按症状查看[常见问题排查](../../../outputs/research-web-architecture/troubleshooting.html)。
