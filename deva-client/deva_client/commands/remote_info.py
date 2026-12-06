"""status / gpu: 连通性与硬件状态。"""
from .. import console
from ..runtime import Ctx, unwrap


def run_status(args, ctx: Ctx) -> int:
    data = unwrap(ctx.transport.health())
    print(f"device:      {ctx.device}")
    print(f"deva-server: {data.get('version', '?')}  ok")
    pf = data.get("platform") or {}
    if pf:
        os_line = pf.get("os_detail") or pf.get("os") or "?"
        machine = pf.get("machine") or ""
        print("server os:   " + os_line + (f"  [{machine}]" if machine else ""))
        if pf.get("win_ver"):
            extra = [x for x in (pf.get("service_pack"), pf.get("product_type")) if x]
            print(f"  windows:   {pf['win_ver']}" + (" · " + " · ".join(extra) if extra else ""))
    print(f"url:         {ctx.url}")
    print(f"workspace:   {ctx.workspace}")
    print(f"token:       {ctx.token[:4]}***")
    return 0


def run_gpu(args, ctx: Ctx) -> int:
    data = unwrap(ctx.transport.gpu())
    gpus = data.get("gpus", [])
    if not gpus:
        print(data.get("error") or "no GPU")
        return 0
    print(f"{'idx':>3} {'name':<20} {'util%':>6} {'mem':>16} {'temp':>5}")
    for g in gpus:
        mem = f"{g['mem_used']}/{g['mem_total']}MiB"
        print(f"{g['index']:>3} {g['name']:<20} {g['util']:>6} {mem:>16} {g['temp']:>5}C")
    return 0
