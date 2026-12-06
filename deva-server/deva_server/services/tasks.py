"""任务服务: 提交脚本 / 前台流式执行 / 结束回收 / 取消。

与 HTTP 解耦: 不 import fastapi, 只抛普通异常, 由路由层转成 HTTPException。
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from ..infra.logging_setup import get_logger
from ..infra.paths import is_within, safe_rel_path, workspace_root
from ..infra.platform_info import (
    IS_WINDOWS, kill_proc_group, popen_kwargs, shell_cmd_prefix, venv_bin_dir,
)
from ..infra.procs import PROCS
from . import sse

log = get_logger()


class ServiceError(Exception):
    """业务错误, 路由层转 4xx/5xx。"""


@dataclass
class RunSpec:
    script: str
    args: list
    env: str | None
    gpu: str | None
    cwd: str
    workspace: str
    shell: bool = False      # True: script 当 shell 命令跑; False: 当脚本路径用 python 跑


def new_task_id() -> str:
    return uuid.uuid4().hex[:8]


class TaskService:
    def __init__(self, settings, db, env_service):
        self.s = settings
        self.db = db
        self.envs = env_service
        self.logs_dir = settings.logs_dir
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    # ---------- 内部 ----------
    def _cwd(self, workspace: str, cwd: str) -> Path:
        root = workspace_root(self.s.work_root, workspace).resolve()
        cand = Path(os.path.normpath(os.path.join(str(root), str(safe_rel_path(cwd or ".")))))
        if not is_within(cand, root):
            raise ServiceError("cwd escapes workspace")
        return cand

    def _build_cmd(self, spec: RunSpec) -> list:
        if spec.shell:
            cmd = spec.script + (" " + " ".join(spec.args) if spec.args else "")
            return shell_cmd_prefix() + [cmd]
        if spec.env:
            return [str(self.envs.python(spec.env)), spec.script] + list(spec.args)
        return [sys.executable, spec.script] + list(spec.args)

    def _build_env(self, spec: RunSpec, *, use_venv_path: bool = False) -> dict:
        env = os.environ.copy()
        if use_venv_path and spec.env:
            d = self.envs.env_dir(spec.env)
            bin_dir = str(d / venv_bin_dir(d))
            env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
            env["VIRTUAL_ENV"] = str(d)
        if spec.gpu is not None:
            env["CUDA_VISIBLE_DEVICES"] = spec.gpu
        return env

    def _record(self, task_id: str, spec: RunSpec, pid: int):
        self.db.insert({
            "id": task_id, "script": spec.script, "args": json.dumps(spec.args),
            "status": "running", "pid": pid, "env": spec.env, "gpu": spec.gpu,
            "cwd": spec.cwd, "workspace": spec.workspace, "started": time.time(),
            "finished": None, "returncode": None,
        })

    # ---------- 异步提交 ----------
    def submit(self, spec: RunSpec) -> dict:
        task_id = new_task_id()
        cwd = self._cwd(spec.workspace, spec.cwd)
        log_path = self.logs_dir / f"{task_id}.log"
        logf = open(log_path, "w", buffering=1)
        cmd = self._build_cmd(spec)
        env = self._build_env(spec)
        log.info("submit task=%s script=%s env=%s gpu=%s ws=%s cwd=%s",
                 task_id, spec.script, spec.env or "-", spec.gpu or "-",
                 spec.workspace, spec.cwd)
        try:
            proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=logf,
                                    stderr=subprocess.STDOUT, env=env, **popen_kwargs())
        except Exception as e:
            log.exception("submit task=%s failed to start: %s", task_id, e)
            logf.write(f"[deva-server] failed to start: {e}\n")
            logf.close()
            raise ServiceError(f"start failed: {e}")

        self._record(task_id, spec, proc.pid)
        PROCS.add(task_id, proc)
        threading.Thread(target=self._reap, args=(task_id, proc, logf), daemon=True).start()
        log.info("start task=%s pid=%s cmd=%s", task_id, proc.pid, " ".join(cmd))
        return {"task_id": task_id, "pid": proc.pid}

    def _reap(self, task_id: str, proc: subprocess.Popen, logf):
        """后台线程: 等进程结束, 落状态。"""
        proc.wait()
        status = "done" if proc.returncode == 0 else "failed"
        self.db.finish(task_id, status, proc.returncode)
        log.info("task=%s finished status=%s rc=%s", task_id, status, proc.returncode)
        try:
            logf.close()
        except Exception:
            pass
        PROCS.pop(task_id)

    # ---------- 前台流式 ----------
    def _spawn_stream(self, cmd: list, cwd: Path, env: dict) -> subprocess.Popen:
        try:
            return subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, env=env, **popen_kwargs())
        except Exception as e:
            raise ServiceError(f"start failed: {e}")

    def stream(self, spec: RunSpec, reason: str = "exec"):
        """返回 (task_id, SSE 生成器)。调用方包成 StreamingResponse。"""
        task_id = new_task_id()
        cwd = self._cwd(spec.workspace, spec.cwd)
        cmd = self._build_cmd(spec)
        env = self._build_env(spec, use_venv_path=spec.shell)
        log.info("%s task=%s script=%s cmd=%s", reason, task_id, spec.script, " ".join(cmd))
        proc = self._spawn_stream(cmd, cwd, env)
        self._record(task_id, spec, proc.pid)
        PROCS.add(task_id, proc)
        return task_id, self._stream_gen(task_id, proc, reason)

    def stream_pinned(self, spec: RunSpec, pinned_cmd: list, cwd_abs: Path,
                      reason: str = "env-pip"):
        """流式执行一条固定命令 (如 pip), 工作目录为绝对路径, 不框在 workspace 下。"""
        task_id = new_task_id()
        env = self._build_env(spec)
        log.info("%s task=%s cmd=%s", reason, task_id, " ".join(pinned_cmd))
        proc = self._spawn_stream(pinned_cmd, cwd_abs, env)
        self._record(task_id, spec, proc.pid)
        PROCS.add(task_id, proc)
        return task_id, self._stream_gen(task_id, proc, reason)

    def _stream_gen(self, task_id: str, proc: subprocess.Popen, reason: str):
        try:
            for chunk in sse.iter_proc_output(proc):
                yield sse.stdout_event(chunk)
            proc.wait()
            status = "done" if proc.returncode == 0 else "failed"
            self.db.finish(task_id, status, proc.returncode)
            log.info("%s task=%s finished status=%s rc=%s",
                     reason, task_id, status, proc.returncode)
            yield sse.end_event(status, proc.returncode)
        except GeneratorExit:
            # 客户端断开 → 杀整组
            kill_proc_group(proc, force=True)
            self.db.mark_killed(task_id)
            log.info("%s task=%s client disconnected, killed", reason, task_id)
        finally:
            PROCS.pop(task_id)

    # ---------- 查询 / 取消 ----------
    def list_tasks(self, all_: bool) -> list:
        return self.db.all(include_finished=bool(all_))

    def get_task(self, task_id: str) -> dict:
        row = self.db.get(task_id)
        if not row:
            raise ServiceError("no such task")
        return row

    def log_path(self, task_id: str) -> Path:
        f = self.logs_dir / f"{task_id}.log"
        if not f.exists():
            raise ServiceError("no log file")
        return f

    def read_log(self, task_id: str, tail: int = 0) -> str:
        text = self.log_path(task_id).read_text(errors="replace")
        if tail and tail > 0:
            text = "\n".join(text.splitlines()[-tail:])
        return text

    def follow_log(self, task_id: str, tail: int = 0):
        """SSE 生成器: 跟随日志直到任务结束。"""
        f = self.log_path(task_id)

        def gen():
            with open(f, "r", encoding="utf-8", errors="replace") as fh:
                if tail and tail > 0:
                    for line in fh.readlines()[-tail:]:
                        yield sse.log_event(line)
                else:
                    fh.seek(0, 2)
                while True:
                    line = fh.readline()
                    if line:
                        yield sse.log_event(line)
                        continue
                    status = self.db.status(task_id)
                    if status and status not in ("running", "pending"):
                        yield sse.end_event(status)
                        break
                    time.sleep(0.3)

        log.info("logs follow task=%s tail=%s", task_id, tail)
        return gen()

    def kill(self, task_id: str) -> bool:
        self.db.mark_killed(task_id)      # 先标记, 防与 reap 竞态
        proc = PROCS.get(task_id)
        killed = False
        if proc and proc.poll() is None:
            kill_proc_group(proc)
            killed = True
        log.info("kill task=%s killed=%s", task_id, killed)
        return killed
