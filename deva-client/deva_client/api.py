"""向后兼容层: 老版本 ``from deva_client.api import Client, DevaError``。

新版实现已拆到 ``transport.Transport``。这里保留 ``Client`` 名字, 并补上
老代码可能依赖的私有方法 ``_req`` (已在 Transport 中提供)。
"""
from .errors import DevaError
from .transport import CLIENT_UA, Transport

# 旧名 → 新实现
Client = Transport

__all__ = ["Client", "Transport", "DevaError", "CLIENT_UA"]
