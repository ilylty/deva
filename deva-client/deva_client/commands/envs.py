"""env / pip: 远端 venv 环境管理。"""
import sys

from .. import console
from ..runtime import Ctx, unwrap


def run_env(args, ctx: Ctx) -> int:
    t = ctx.transport
    action = args.env_action

    if action == "ls":
        data = unwrap(t.env_ls())
        envs = data.get("envs", [])
        print(f"envs_dir: {data.get('envs_dir')}")
        if not envs:
            print("(无环境, 用 `deva env create <name>` 创建)")
            return 0
        for e in envs:
            pkgs = e.get("packages")
            suffix = f"  ({pkgs} pkgs)" if pkgs is not None else ""
            print(f"  {e['name']:<20} {e.get('python', '?'):<28}{suffix}")
        return 0

    if action == "create":
        data = unwrap(t.env_create(args.name, python=args.python))
        print(f"已创建环境 {data['name']} @ {data['dir']}")
        return 0

    if action == "run":
        resp = t.env_run(args.name, args.cmd, cwd=args.cwd, workspace=ctx.workspace)
        rc, status = console.stream_to_stdout(resp)
        print(f"\n[env-run] 结束: status={status} rc={rc}", file=sys.stderr)
        return rc or 0

    raise ValueError(f"未知 env 子命令: {action}")


def run_pip(args, ctx: Ctx) -> int:
    resp = ctx.transport.env_pip(args.name, args.action,
                                 packages=args.packages, extra=args.extra)
    rc, status = console.stream_to_stdout(resp)
    print(f"\n[pip] 结束: status={status} rc={rc}", file=sys.stderr)
    return rc or 0
