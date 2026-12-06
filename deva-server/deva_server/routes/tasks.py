"""任务与执行相关路由: /health /run /exec /tasks* /gpu。"""
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..responses import ok
from ..services.gpu import query_gpu
from ..services.tasks import RunSpec
from ..infra.platform_info import platform_info
from ..infra.settings import VERSION


class RunReq(BaseModel):
    script: str
    args: list[str] = []
    env: str | None = None       # venv 环境名
    gpu: str | None = None       # CUDA_VISIBLE_DEVICES
    cwd: str = "."               # 相对 workspace 根
    workspace: str = "default"


def build(tasks, auth) -> APIRouter:
    """依赖注入: 任务服务 + 鉴权依赖。"""
    r = APIRouter()

    @r.get("/health")
    def health():
        return ok({"ok": True, "version": VERSION, "platform": platform_info()})

    @r.post("/run")
    def run(req: RunReq, _ = Depends(auth)):
        spec = RunSpec(script=req.script, args=req.args, env=req.env, gpu=req.gpu,
                       cwd=req.cwd, workspace=req.workspace, shell=False)
        return ok(tasks.submit(spec))

    @r.post("/exec")
    def exec_run(req: RunReq, _ = Depends(auth)):
        """前台同步执行 shell 命令, SSE 流式回传。"""
        spec = RunSpec(script=req.script, args=req.args, env=req.env, gpu=req.gpu,
                       cwd=req.cwd, workspace=req.workspace, shell=True)
        _, gen = tasks.stream(spec, reason="exec")
        return StreamingResponse(gen, media_type="text/event-stream")

    @r.get("/tasks")
    def list_tasks(all: bool = False, _ = Depends(auth)):
        return ok(tasks.list_tasks(all))

    @r.get("/tasks/{task_id}")
    def get_task(task_id: str, _ = Depends(auth)):
        return ok(tasks.get_task(task_id))

    @r.get("/tasks/{task_id}/logs")
    def get_logs(task_id: str, tail: int = 0, follow: bool = False, _ = Depends(auth)):
        if not follow:
            return ok({"log": tasks.read_log(task_id, tail), "tail": tail})
        return StreamingResponse(tasks.follow_log(task_id, tail),
                                 media_type="text/event-stream")

    @r.post("/tasks/{task_id}/kill")
    def kill_task(task_id: str, _ = Depends(auth)):
        return ok({"task_id": task_id, "killed": tasks.kill(task_id)})

    @r.get("/gpu")
    def gpu(_ = Depends(auth)):
        return ok(query_gpu())

    return r
