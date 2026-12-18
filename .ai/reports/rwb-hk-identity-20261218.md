# 港股资料和财报身份校验

macOS 功能开发。开发页复现 99999.HK 非现金分派记录显示财报。首次检查提示需同步模块说明，现已补充。公司资料、财报各五个异常样本修复前 8 失败、2 通过，修复后加两个正常样本共 12 通过。历史日线不变。原表见[来源审计](../../docs/overseas-source-audit.md)。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在国金现有公司资料筛选中复用目录的证券状态、普通股与临时代码条件，沿用来源错误和日志处理，不改接口、授权或存储。","diagrams":[]} -->
