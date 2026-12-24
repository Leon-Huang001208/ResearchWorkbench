# 历史净值、实验尝试与对象清单

macOS 功能开发。三个模块接收调用方注入的证据。对象清单读取器尚未挂载，历史净值与试验核对不改变业务准入。原三个独立测试模块未被固定分片选中。历史净值 6 例和实验尝试 4 例并入 `test_event_studies.py`，清单授权与完整性 7 例并入 `test_multiuser_accounts.py`，沿用原有分片配置。未执行远端 CI、生产数据验证或部署。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"读取器复核账号和配额根，只处理注入的清单，未接入网关或增加后台服务。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"历史净值选版与实验尝试核对沿用进程内输入，不增加路由、数据源或持久化。","diagrams":[]} -->
