"""deva 客户端: 远程算力调度 CLI (零第三方依赖)。

分层:
    transport  ── 纯 HTTP, 只认 URL+token
    config     ── 多设备注册表 + 设备选择
    runtime    ── 一次命令的设备上下文, 造 transport
    scan       ── 本地文件扫描 + .devaignore
    syncer     ── 并行同步引擎 (线程池)
    console    ── 线程安全输出 + SSE 解码
    commands/  ── 各子命令实现
    cli        ── 参数解析 + 分发 (无业务逻辑)
"""

__version__ = "0.3.0"

__all__ = ["__version__"]
