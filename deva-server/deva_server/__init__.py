"""deva-server: 远程算力调度服务端。

分层 (依赖单向, 上层依赖下层, 下层不反向 import):

    server.py          启动器: 读配置 → build_app() → uvicorn.run
    deva_server.app    组装: 建 FastAPI, 装中间件, 挂路由
    routes/            HTTP 端点, 只做参数校验与调用服务
    services/          业务: 任务执行/venv/同步/文件/GPU
    infra/             基础设施: 配置、路径安全、鉴权、SQLite、日志
"""
