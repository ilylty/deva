"""sync: 并行单向镜像同步 (线程池 + 大文件分片)。"""
from pathlib import Path

from .. import syncer
from ..console import LinePrinter
from ..errors import DevaError
from ..runtime import Ctx


def _mb(n: int) -> str:
    return f"{n / 1024 / 1024:.1f}MiB"


def run_sync(args, ctx: Ctx) -> int:
    root = Path(args.root or ctx.cfg.get("local_root") or ".").expanduser().resolve()
    if not root.is_dir():
        raise DevaError(f"local root 不是目录: {root}")

    jobs = args.jobs or ctx.cfg.get("sync_jobs") or syncer.DEFAULT_JOBS
    timeout = args.timeout or 600.0
    threshold = args.chunk_threshold or syncer.DEFAULT_CHUNK_THRESHOLD
    chunk_size = args.chunk_size or syncer.DEFAULT_CHUNK_SIZE
    retries = args.retries if args.retries is not None else syncer.DEFAULT_RETRIES
    printer = LinePrinter()

    files = syncer.collect(root)
    upload, delete = syncer.plan(ctx.transport, ctx.workspace, files)

    big = sum(1 for p in upload if files[p]["size"] > threshold)
    print(f"sync device={ctx.device} ws={ctx.workspace} root={root}")
    print(f"  本地 {len(files)} 文件, 待上传 {len(upload)} (其中 {big} 个走分片), "
          f"待删除 {len(delete)}")
    print(f"  并发 {jobs} 线程, 分片阈值 {_mb(threshold)} / 块大小 {_mb(chunk_size)}, "
          f"单块重试 {retries} 次")
    if not upload and not delete:
        print("完成 (已是最新)")
        return 0

    def make_transport():
        return ctx.make_transport(timeout=timeout)

    try:
        result = syncer.run(
            root=root, files=files, workspace=ctx.workspace,
            upload=upload, delete=delete, make_transport=make_transport,
            jobs=jobs, timeout=timeout, printer=printer,
            chunk_threshold=threshold, chunk_size=chunk_size, retries=retries,
        )
    except KeyboardInterrupt:
        return 130

    parts = [f"{result.total_ok} 项", f"{result.elapsed:.1f}s"]
    if result.chunked_files:
        parts.append(f"{result.chunked_files} 个分片文件")
    if result.retries:
        parts.append(f"{result.retries} 次重试")
    if result.failed:
        parts.append(f"{result.failed} 失败")
    print("完成: " + " / ".join(parts))
    return 1 if result.failed else 0
