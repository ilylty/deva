"""鉴权: Bearer token 依赖。

FastAPI Depends 用一个可调用对象, 这里做成工厂, 让 token 由 Settings 注入,
避免模块级全局变量。
"""
from fastapi import Header, HTTPException

from .logging_setup import get_logger

log = get_logger()


def make_auth(token: str):
    """返回一个可注入 FastAPI 的依赖函数。"""

    def auth(authorization: str | None = Header(default=None)) -> None:
        if not authorization or not authorization.startswith("Bearer "):
            log.warning("auth failed: missing bearer token")
            raise HTTPException(status_code=401, detail="missing bearer token")
        if authorization.split(" ", 1)[1] != token:
            log.warning("auth failed: bad token")
            raise HTTPException(status_code=401, detail="bad token")

    return auth
