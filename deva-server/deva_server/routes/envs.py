"""venv 环境路由: /env/ls /env/create /env/run /env/pip。"""
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..responses import ok


class EnvCreateReq(BaseModel):
    name: str
    python: str | None = None


class EnvRunReq(BaseModel):
    name: str
    cmd: str
    cwd: str = "."
    workspace: str = "default"


class EnvPipReq(BaseModel):
    name: str
    action: str                 # install | show | freeze | uninstall
    packages: list[str] = []
    extra: str | None = None


def build(envs, tasks, auth) -> APIRouter:
    r = APIRouter()

    @r.get("/env/ls")
    def env_ls(_ = Depends(auth)):
        return ok({"envs": envs.list(), "envs_dir": str(envs.envs_dir)})

    @r.post("/env/create")
    def env_create(req: EnvCreateReq, _ = Depends(auth)):
        return ok(envs.create(req.name, python=req.python))

    @r.post("/env/run")
    def env_run(req: EnvRunReq, _ = Depends(auth)):
        """在指定 venv 中执行 shell 命令 (SSE 流式)。"""
        envs.python(req.name)            # 先校验环境存在
        from ..services.tasks import RunSpec
        spec = RunSpec(script=req.cmd, args=[], env=req.name, gpu=None,
                       cwd=req.cwd, workspace=req.workspace, shell=True)
        _, gen = tasks.stream(spec, reason="env-run")
        return StreamingResponse(gen, media_type="text/event-stream")

    @r.post("/env/pip")
    def env_pip(req: EnvPipReq, _ = Depends(auth)):
        """pip 操作 (SSE 流式)。走任务服务复用流式输出与进程登记。"""
        from ..services.tasks import RunSpec
        py, parts, cwd = envs.pip_cmd(req.name, req.action, req.packages, req.extra)
        spec = RunSpec(script=str(py), args=["-m", "pip"] + parts, env=None, gpu=None,
                       cwd=".", workspace="default", shell=False)
        _, gen = tasks.stream_pinned(spec, pinned_cmd=[str(py), "-m", "pip"] + parts,
                                     cwd_abs=cwd, reason="env-pip")
        return StreamingResponse(gen, media_type="text/event-stream")

    return r
