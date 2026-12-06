"""运行时上下文: 一次 CLI 调用选中哪台设备 + 如何造 transport。

命令模块只依赖本模块和 transport, 不认识全局状态。
"""
from dataclasses import dataclass
from typing import Callable

from . import config
from .errors import DevaError
from .transport import Transport


def unwrap(resp: dict):
    """统一响应壳: {"ok":true,"data":...} / {"ok":false,"error":...}"""
    if not isinstance(resp, dict) or not resp.get("ok"):
        detail = (resp or {}).get("error") or (resp or {}).get("detail") or "unknown error"
        raise DevaError(str(detail))
    return resp.get("data")


@dataclass
class Ctx:
    """一次命令执行的设备上下文。"""

    device: str
    cfg: dict

    @property
    def workspace(self) -> str:
        return self.cfg.get("workspace") or "default"

    @property
    def url(self) -> str:
        return self.cfg.get("url") or ""

    @property
    def token(self) -> str:
        return self.cfg.get("token") or ""

    def make_transport(self, timeout: float | None = None) -> Transport:
        """造一个新 transport。并行任务必须各自调用, 不复用实例。"""
        t = timeout if timeout is not None else self.cfg.get("timeout")
        if t:
            return Transport(self.url, self.token, timeout=float(t))
        return Transport(self.url, self.token)

    @property
    def transport(self) -> Transport:
        return self.make_transport()


def load_ctx(device: str | None = None) -> Ctx:
    """按优先级 (--device > 项目文件 > 全局 active) 载入上下文。"""
    try:
        name, cfg = config.resolve(device)
    except KeyError as e:
        raise DevaError(str(e.args[0])) from None
    return Ctx(device=name, cfg=cfg)


TransportFactory = Callable[[], Transport]
