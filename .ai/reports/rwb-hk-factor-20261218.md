# 华源港股评分代码修复

Mac mini 功能开发。2026-12-18 登录开发 Web 查询 2026-09-23，0700.HK 有记录，00700.HK 返回空。参数绑定测试修复前复现，修复后量化模块 3 项通过。首次项目约束提示缺少模块说明和复核记录，随后补齐。数据时效及证书提示见[来源审计](../../docs/overseas-source-audit.md)。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅华源 score_hk 在原只读参数校验后转换补位零，保留各模型路由、参数化查询、授权和原始证券字段。","diagrams":[]} -->
