"""统一响应壳 + 业务异常 → HTTP 状态码映射。"""
from fastapi.responses import JSONResponse

from .services.chunks import ChunkError
from .services.envs import EnvError
from .services.files import FileError
from .services.sync import SyncError
from .services.tasks import ServiceError


def ok(data=None) -> dict:
    return {"ok": True, "data": data}


def fail(message: str) -> dict:
    return {"ok": False, "error": message}


# 业务异常 → 统一响应壳。HTTPException 交给 FastAPI 默认处理 ({"detail": ...}),
# 老客户端已按 detail/error 两种字段兼容解析。
_SERVICE_ERRORS = (ChunkError, EnvError, FileError, SyncError, ServiceError)


def install_exception_handlers(app):
    """把服务层异常转成统一响应壳, 避免每个路由写 try/except。"""

    @app.exception_handler(ChunkError)
    @app.exception_handler(EnvError)
    @app.exception_handler(FileError)
    @app.exception_handler(SyncError)
    @app.exception_handler(ServiceError)
    async def _service_error(request, exc):
        return JSONResponse(status_code=400, content=fail(str(exc)))

    return app
