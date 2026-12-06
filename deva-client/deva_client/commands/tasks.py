"""ps / logs / kill: 任务生命周期。"""
import sys
import time

from .. import console
from ..errors import DevaError
from ..runtime import Ctx, unwrap


def run_ps(args, ctx: Ctx) -> int:
    rows = unwrap(ctx.transport.tasks(all=args.all))
    if not rows:
        print("(no tasks)" if args.all else "(no running tasks)")
        return 0
    print(f"{'id':<10} {'status':<11} {'script':<24} {'env':<10} {'gpu':<5} {'started':<20}")
    for r in rows:
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(r["started"])) if r["started"] else "-"
        print(f"{r['id']:<10} {r['status']:<11} {str(r['script'])[:24]:<24} "
              f"{(r['env'] or '-'):<10} {(r['gpu'] or '-'):<5} {ts:<20}")
    return 0


def run_logs(args, ctx: Ctx) -> int:
    if args.follow:
        return _follow(args, ctx)
    data = unwrap(ctx.transport.logs(args.task_id, tail=args.tail))
    log = data.get("log") or ""
    console.write_raw(log)
    if log and not log.endswith("\n"):
        console.write_raw("\n")
    return 0


def _follow(args, ctx: Ctx) -> int:
    resp = ctx.transport.logs_follow(args.task_id, tail=args.tail)
    try:
        for ev in console.read_sse(resp):
            t = ev.get("type")
            if t == "log":
                console.write_raw(ev.get("data", ""))
            elif t == "end":
                print(f"\n[logs] 任务结束: {ev.get('status')}", file=sys.stderr)
                break
    except KeyboardInterrupt:
        print("\n[logs] 已停止", file=sys.stderr)
    return 0


def run_kill(args, ctx: Ctx) -> int:
    data = unwrap(ctx.transport.kill(args.task_id))
    print(f"task {args.task_id}: killed={data.get('killed')}")
    return 0
