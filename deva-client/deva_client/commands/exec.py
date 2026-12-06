"""run / exec: 远端脚本与 shell 执行。"""
import sys

from .. import console
from ..runtime import Ctx, unwrap


def _script_args(args) -> list:
    return [a for a in (args.script_args or []) if a != "--"]


def run_run(args, ctx: Ctx) -> int:
    data = unwrap(ctx.transport.run(
        script=args.script,
        args=_script_args(args),
        env=args.env,
        gpu=args.gpu,
        cwd=args.cwd,
        workspace=ctx.workspace,
    ))
    print(f"submitted task {data['task_id']}  pid={data.get('pid')}  workspace={ctx.workspace}")
    print(f"  deva logs {data['task_id']} -f   # 看日志")
    print(f"  deva kill {data['task_id']}      # 取消")
    return 0


def run_exec(args, ctx: Ctx) -> int:
    resp = ctx.transport.exec_run(
        args.script, _script_args(args), env=args.env, gpu=args.gpu,
        cwd=args.cwd, workspace=ctx.workspace,
    )
    rc = 0
    for ev in console.read_sse(resp):
        t = ev.get("type")
        if t == "stdout":
            console.write_raw(ev.get("data", ""))
        elif t == "end":
            rc = ev.get("returncode", 0)
            print(f"\n[exec] {ev.get('status')} returncode={rc}", file=sys.stderr)
            break
    return rc or 0
