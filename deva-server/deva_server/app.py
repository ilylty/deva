"""应用组装: 建服务实例, 装中间件与异常处理, 挂路由。

这是唯一知道「有哪些服务」的地方; 每条路由只拿到自己需要的服务。
"""
import time

from fastapi import FastAPI, Request

from .infra.logging_setup import get_logger, setup_logging
from .infra.procs import PROCS
from .infra.security import make_auth
from .infra.settings import VERSION
from .infra.taskdb import TaskDB
from .responses import install_exception_handlers
from .routes import envs as envs_routes
from .routes import files as files_routes
from .routes import sync as sync_routes
from .routes import tasks as tasks_routes
from .services.chunks import ChunkStore
from .services.envs import EnvService
from .services.files import FileService
from .services.sync import SyncService
from .services.tasks import TaskService

log = get_logger()


def build_app(settings) -> FastAPI:
    settings.ensure_dirs()
    setup_logging(settings.log_file)

    db = TaskDB(settings.db_path)
    db.init()

    env_service = EnvService(settings.envs_dir)
    tasks = TaskService(settings, db, env_service)
    sync = SyncService(settings.work_root, settings.manifests_dir)
    chunks = ChunkStore(settings.work_root)
    files = FileService(settings.work_root)
    auth = make_auth(settings.token)

    app = FastAPI(title="deva-server", version=VERSION)
    install_exception_handlers(app)

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        start = time.time()
        path = request.url.path
        is_health = path == "/health"
        try:
            response = await call_next(request)
        except Exception:
            dur = (time.time() - start) * 1000
            log.exception("%s %s -> ERROR %.0fms", request.method, path, dur)
            raise
        dur = (time.time() - start) * 1000
        msg = f"{request.method} {path} -> {response.status_code} {dur:.0f}ms"
        if response.status_code >= 400:
            log.warning(msg)
        elif is_health:
            log.debug(msg)
        else:
            log.info(msg)
        return response

    app.include_router(tasks_routes.build(tasks, auth))
    app.include_router(envs_routes.build(env_service, tasks, auth))
    app.include_router(sync_routes.build(sync, chunks, auth))
    app.include_router(files_routes.build(files, auth))

    app.state.settings = settings
    app.state.db = db
    app.state.procs = PROCS
    return app


def create():
    """uvicorn --reload 入口 (import string): 从 DEVA_CONFIG 或默认路径读配置。"""
    import os
    from pathlib import Path as _P
    from .infra.settings import load_settings

    cfg = os.environ.get("DEVA_CONFIG") or str(_P(__file__).resolve().parent.parent / "config.json")
    setup_logging(load_settings(cfg).log_file)
    return build_app(load_settings(cfg))
