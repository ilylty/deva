"""ls / cat / fetch / rm: 远端文件操作。"""
import os
import sys
import tarfile
import tempfile
from pathlib import Path

from .. import downloader
from ..console import LinePrinter
from ..errors import DevaError
from ..runtime import Ctx, unwrap

# 超过该大小的文件走分块并行下载
FETCH_CHUNK_THRESHOLD = 8 * 1024 * 1024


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
    printer = LinePrinter()

    # 先探远端类型与大小, 决定直拉还是分块并行
    try:
        st = unwrap(ctx.transport.download_stat(ctx.workspace, remote))
    except DevaError:
        st = {}          # 老服务端没有 /download/stat, 回落整文件拉取

    if st.get("type") == "file":
        target = Path(local or Path(remote).name)
        size = int(st.get("size") or 0)
        if size > (args.chunk_threshold or FETCH_CHUNK_THRESHOLD):
            jobs = args.jobs or ctx.cfg.get("sync_jobs") or downloader.DEFAULT_JOBS
            print(f"分块下载 {remote} ({size}B) → {target}  并发 {jobs}, "
                  f"块 {args.chunk_size / 1024 / 1024:.0f}MiB")
            r = downloader.download_chunked(
                transport_factory=lambda: ctx.make_transport(timeout=args.timeout),
                workspace=ctx.workspace,
                remote_path=remote,
                local_path=target,
                jobs=jobs,
                chunk_size=args.chunk_size or downloader.DEFAULT_CHUNK_SIZE,
                retries=args.retries,
                printer=printer,
            )
            if not r.ok:
                raise DevaError(r.errors[0][2] if r.errors else "分块下载失败")
            tail = f", {r.retries} 次重试" if r.retries else ""
            print(f"文件已拉取: {target} ({r.size}B, {r.chunks} 块, "
                  f"{r.elapsed:.1f}s{tail})")
            return 0
        # 小文件: 单连接
        n, _ = ctx.transport.download_file(ctx.workspace, remote, str(target))
        print(f"文件已拉取: {target} ({n}B)")
        return 0

    # 目录或未知类型: 整包 tar
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".bin")
    tmp.close()
    try:
        size, ctype = ctx.transport.download_file(ctx.workspace, remote, tmp.name)
    except DevaError:
        os.unlink(tmp.name)
        raise

    target = local or Path(remote).name
    if "x-tar" in ctype:
        Path(target).mkdir(parents=True, exist_ok=True)
        try:
            with tarfile.open(tmp.name, mode="r:*") as tar:
                tar.extractall(target)
        finally:
            os.unlink(tmp.name)
        print(f"目录已拉取: {target}/ ({size}B tar)")
        return 0

    parent = os.path.dirname(str(target))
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
