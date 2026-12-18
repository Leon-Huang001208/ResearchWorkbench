# 私网用户实例启动失败隔离

使用合成子进程复现身份拒绝和清理失败后下一次请求返回 `runtime_process_exited`。将失败实例移出可用池，保留归属跟踪、容量和原池停止重试。文件变化诊断不作为身份验证依据。此修复不能接管已退出网关的实例，也不解除同次开机保护。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在原 RuntimePool 内分离启动清理未完成的实例，复用既有进程组、用户归属和容量管理。网关及用户 Web、DSH 进程拓扑、认证边界和持久化文件保持不变。","diagrams":[]} -->
