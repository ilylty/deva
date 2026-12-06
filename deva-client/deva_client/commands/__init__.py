"""命令实现。每个子命令一个模块, 统一签名 ``run(args, ctx) -> int|None``。

约定:
- 业务错误抛 DevaError, 由 cli.main 统一转成退出码 1。
- 不进 sys.exit (除确需返回码时 return int), 保持可测试。
"""
