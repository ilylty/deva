"""并行同步引擎: manifest 差集 → 线程池并发上传/删除。

上传策略按文件大小自动分流:
    小文件 → 单请求直传 (/sync/file)
    大文件 → 切块并行传 (/sync/part), 支持断点续传与单块重试

与被调方解耦: 只要求传入 ``make_transport()`` 工厂, 每个任务自建 Transport。
urllib 的 opener 共享全局状态, 每线程独立实例最省心。
"""
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import chunked, scan as scanmod
from .console import LinePrinter
from .errors import DevaError

DEFAULT_JOBS = 8

# 超过该大小的文件走分片 (单请求太脆弱)
DEFAULT_CHUNK_THRESHOLD = 8 * 1024 * 1024      # 8 MiB
DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024           # 4 MiB
DEFAULT_RETRIES = 3


@dataclass
class SyncResult:
    uploaded: int = 0
    deleted: int = 0
    failed: int = 0
    retries: int = 0
    chunked_files: int = 0
    resumed_bytes: int = 0
    elapsed: float = 0.0
    errors: list = field(default_factory=list)   # [(label, path, message)]

    @property
    def total_ok(self) -> int:
        return self.uploaded + self.deleted


def _unwrap(resp: dict):
    if not isinstance(resp, dict) or not resp.get("ok"):
        detail = (resp or {}).get("error") or (resp or {}).get("detail") or "unknown error"
        raise DevaError(str(detail))
    return resp.get("data")


def collect(root: Path, ignore_patterns: list[str] | None = None) -> dict:
    """扫描并返回 manifest dict。patterns 为 None 时自动读 .devaignore。"""
    patterns = scanmod.load_ignore(root) if ignore_patterns is None else ignore_patterns
    return scanmod.scan(root, patterns)


def plan(transport, workspace: str, files: dict) -> tuple[list, list]:
    """向服务端要差集, 返回 (to_upload, to_delete)。"""
    diff = _unwrap(transport.sync_manifest(workspace, files))
    return list(diff.get("to_upload") or []), list(diff.get("to_delete") or [])


def _upload_whole(root: Path, path: str, info: dict, transport_factory: Callable,
                  workspace: str, retries: int, backoff: float) -> None:
    """小文件: 整文件直传, 失败按指数退避重试。"""
    payload = (root / path).read_bytes()
    last = None
    for attempt in range(retries + 1):
        try:
            _unwrap(transport_factory().sync_upload(workspace, path, info["mtime"],
                                                   info["size"], payload))
            return
        except (DevaError, OSError) as e:
            last = e
            if attempt < retries:
                time.sleep(backoff ** attempt)
                continue
    raise DevaError(f"重试 {retries} 次仍失败: {last}")


def run(
    root: Path,
    files: dict,
    workspace: str,
    upload: list,
    delete: list,
    make_transport: Callable,
    jobs: int = DEFAULT_JOBS,
    timeout: float = 600.0,
    printer: LinePrinter | None = None,
    chunk_threshold: int = DEFAULT_CHUNK_THRESHOLD,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    retries: int = DEFAULT_RETRIES,
    backoff: float = 1.5,
) -> SyncResult:
    """并发执行上传/删除。

    make_transport: 无参工厂, 必须返回新的 transport 实例。
    返回 SyncResult; 单项失败不中断其余任务。
    """
    printer = printer or LinePrinter()
    jobs = max(1, int(jobs))
    result = SyncResult()
    if not upload and not delete:
        return result

    def do_upload(path: str) -> str:
        info = files[path]
        size = info["size"]
        if size > chunk_threshold:
            r = chunked.upload_chunked(
                src=root / path,
                transport_factory=make_transport,
                workspace=workspace,
                path=path,
                mtime=info["mtime"],
                chunk_size=chunk_size,
                jobs=jobs,
                retries=retries,
                backoff=backoff,
                printer=printer,
                label=path,
            )
            if not r.ok:
                raise DevaError(r.errors[0][2] if r.errors else "分片上传失败")
            result.retries += r.retries
            result.chunked_files += 1
            result.resumed_bytes += r.reused * chunk_size
            extra = f", {r.retries} 次重试" if r.retries else ""
            reuse = f", 续传 {r.reused} 块" if r.reused else ""
            return f"  + {path} ({size}B, {r.uploaded} 块{reuse}{extra})"

        _upload_whole(root, path, info, make_transport, workspace, retries, backoff)
        return f"  + {path} ({size}B)"

    def do_delete(path: str) -> str:
        _unwrap(make_transport().sync_delete(workspace, path))
        return f"  - {path}"

    queue = [("upload", do_upload, p) for p in upload] + \
            [("delete", do_delete, p) for p in delete]

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=jobs, thread_name_prefix="sync") as pool:
        futures = {pool.submit(fn, p): (label, p) for label, fn, p in queue}
        try:
            for fut in as_completed(futures):
                label, path = futures[fut]
                try:
                    printer.out(fut.result())
                    if label == "upload":
                        result.uploaded += 1
                    else:
                        result.deleted += 1
                except (DevaError, OSError) as e:
                    result.failed += 1
                    result.errors.append((label, path, str(e)))
                    printer.err(f"  ! {label} {path} 失败: {e}")
        except KeyboardInterrupt:
            pool.shutdown(wait=False, cancel_futures=True)
            printer.err("\n[sync] 已中断 (已完成部分不回滚)")
            result.elapsed = time.time() - t0
            raise
    result.elapsed = time.time() - t0
    return result
