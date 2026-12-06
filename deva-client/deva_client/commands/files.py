"""ls / cat / fetch / rm: 远端文件操作。"""
import os
import sys
import tarfile
import tempfile
from pathlib import Path

from ..errors import DevaError
from ..runtime import Ctx, unwrap


def run_ls(args, ctx: Ctx) -> int:
    data = unwrap(ctx.transport.ls(ctx.workspace, args.path or "."))
    items = data.get("items", [])
    print(f"{data.get('path', '.')}  ({len(items)} 项)")
    for it in items:
        t = "d" if it["type"] == "dir" else "f"
        size = it["size"] if it["type"] == "file" else ""
        print(f"  {t} {it['name']:<32} {size}")
    return 0


def run_cat(args, ctx: Ctx) -> int:
    data = unwrap(ctx.transport.cat(ctx.workspace, args.path))
    content = data.get("content") or ""
    sys.stdout.write(content)
    if content and not content.endswith("\n"):
        sys.stdout.write("\n")
    return 0


def run_fetch(args, ctx: Ctx) -> int:
    remote, local = args.remote_path, args.local_path
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".bin")
    tmp.close()
    try:
        size, ctype = ctx.transport.download_file(ctx.workspace, remote, tmp.name)
    except DevaError:
        os.unlink(tmp.name)
        raise

    if "x-tar" in ctype:
        target = local or Path(remote).name
        Path(target).mkdir(parents=True, exist_ok=True)
        try:
            with tarfile.open(tmp.name, mode="r:*") as tar:
                tar.extractall(target)
        finally:
            os.unlink(tmp.name)
        print(f"目录已拉取: {target}/ ({size}B tar)")
        return 0

    target = local or Path(remote).name
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    os.replace(tmp.name, target)
    print(f"文件已拉取: {target} ({size}B)")
    return 0


def run_rm(args, ctx: Ctx) -> int:
    if not args.yes:
        if not sys.stdin.isatty():
            raise DevaError("非交互模式需 --yes 确认")
        ans = input(f"确认删除 {args.path}? (y/N) ")
        if ans.lower() not in ("y", "yes"):
            print("已取消")
            return 0
    unwrap(ctx.transport.rm(ctx.workspace, args.path))
    print(f"已删除 {args.path}")
    return 0
